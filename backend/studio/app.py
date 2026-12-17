"""FastAPI app: characters, storyboard, job queue, live status over WebSocket.

Run: uvicorn --factory studio.app:create_default --port 8790
"""
import asyncio
import fcntl
import json
import subprocess
import threading
import random
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

import psutil
from fastapi import Body, FastAPI, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from . import config, engines, prompts
from .translate import Translator, has_thai
from .jobs import JobQueue
from .store import Store

APP_DIR = Path(__file__).resolve().parents[2]
HERO_SIZE, VIEW_SIZE, SHOT_SIZE = (1024, 1024), (768, 1024), (1024, 576)
QUALITY = {"draft": (512, 320, 49, "ร่าง"), "final": (768, 448, 97, "จริง")}  # 16:9; 9:16 swaps width and height
EXTEND_LATENTS = 6


def frames_for(seconds, quality: str) -> int:
    """LTX frame count (8k+1 at 24 fps) for a planned shot length; drafts stop at 4 s to stay quick."""
    lo, hi = (49, 193) if quality == "final" else (25, 97)
    n = 8 * round(float(seconds or 4) * 24 / 8) + 1
    return max(lo, min(n, hi))
  # ltx extend adds 8 frames per latent: 48 frames, 2 seconds
EDIT_DEFAULTS = {"order": [], "trims": {}, "xfade": 0.3, "subs": {}, "burn": True, "music": None, "music_vol": 0.25,
                 "keep_audio": True, "strip": True}
SHEET_SEED, SHOT_SEED = 201, 301


def create_default() -> FastAPI:
    return create_app(config.load(APP_DIR / "config.json"))


def create_app(cfg: dict, argv_for: Callable[[dict], list[str]] | None = None,
               ui_dir: Path | None = None, translator=None) -> FastAPI:
    store = Store(Path(cfg["data_dir"]))
    full_cfg = {**config.defaults(), **cfg}

    def on_done(job: dict) -> None:
        t = job.get("target") or {}
        rel = store.rel(job["output"])
        if t.get("kind") == "hero":
            store.update("characters", t["character_id"],
                         lambda c: rel in c["hero_candidates"] or c["hero_candidates"].append(rel))
        elif t.get("kind") == "view":
            def setv(c):
                if c["locked"] or c["hero"] != t.get("hero"):
                    return  # made for an older hero, or the character was locked meanwhile
                c["views"][t["view"]] = rel
                c["view_seeds"][t["view"]] = job["seed"]
            store.update("characters", t["character_id"], setv)
        elif t.get("kind") == "plan":
            shots = json.loads(Path(job["output"]).read_text(encoding="utf-8"))["shots"]
            names = t["names"]
            draft = [{"id": uuid.uuid4().hex[:6], "character_id": names[s["character"]], **{k: s[k] for k in (
                "size", "description", "en", "lighting", "camera", "motion", "duration")}} for s in shots]

            def put(p):
                if t.get("redo"):  # one card again: replace it where it is now, keep its id
                    for i, d in enumerate(p.get("draft") or []):
                        if d.get("id") == t["redo"]:
                            p["draft"][i] = {**draft[0], "id": d["id"]}
                else:
                    p["draft"] = draft
            store.update("projects", t["project_id"], put)
        elif t.get("kind") == "take":
            take = {"path": rel, "seed": job["seed"], "quality": job.get("quality", "draft"),
                    "level": job.get("level", "normal"), "frames": job["frames"], "extended": bool(t.get("extend"))}

            def addt(p):
                for s in p["shots"]:
                    if s["id"] == t["shot_id"] and all(x["path"] != rel for x in s.get("takes", [])):
                        s.setdefault("takes", []).append(take)
                        s["take"] = s.get("take") or rel
            store.update("projects", t["project_id"], addt)
        elif t.get("kind") == "export":
            store.update("projects", t["project_id"], lambda p: p.setdefault("exports", []).append(
                {"path": rel, "folder": store.rel(str(Path(job["output"]).parent)), "created": time.time()}))
        elif t.get("kind") == "shot":
            def adds(p):
                for s in p["shots"]:
                    if s["id"] == t["shot_id"] and rel not in s["candidates"]:
                        s["candidates"].append(rel)
            store.update("projects", t["project_id"], adds)

    def look(c: dict) -> str:
        """The character text every prompt starts with (identity once locked)."""
        return (c.get("identity") or c["description"] or c["name"]).strip()

    def in_english(c: dict, text: str) -> str:
        return (c.get("en") or {}).get(text.strip(), text)

    def prepare(job: dict) -> None:
        """Queue thread, before the image model starts: give Thai character and shot text its English (one
        LM Studio load for everything still untranslated), then rebuild this job's prompt from it."""
        t = job.get("target") or {}
        kind = t.get("kind")
        if kind not in ("hero", "view", "shot", "take"):
            return
        try:
            p = store.get("projects", t["project_id"]) if kind in ("shot", "take") else None
            cids = list(dict.fromkeys(s["character_id"] for s in p["shots"])) if p else [t["character_id"]]
            chars = {cid: store.get("characters", cid) for cid in cids}
            looks = [look(c) for c in chars.values() if c and has_thai(look(c)) and look(c) not in (c.get("en") or {})]
            todo = []
            if p:
                todo += [x for s in p["shots"] for x in (s["description"], s.get("extra", ""), s.get("motion") or "")
                         if has_thai(x) and x not in (s.get("en") or {})]
            got = app.state.translator.translate_many(todo, looks=looks) if todo or looks else {}
            if got:
                for cid, c in chars.items():
                    if c and look(c) in got:
                        chars[cid] = store.update("characters", cid,
                                                  lambda ch: ch.setdefault("en", {}).__setitem__(look(ch), got[look(ch)]))

                def keep(pr):
                    for s in pr["shots"]:
                        for x in (s["description"], s.get("extra", ""), s.get("motion") or ""):
                            if x in got:
                                s.setdefault("en", {})[x] = got[x]
                if p:
                    p = store.update("projects", p["id"], keep)
            if kind in ("shot", "take"):
                s = next(x for x in p["shots"] if x["id"] == t["shot_id"])
                c = chars[s["character_id"]]
                job["prompt"] = (prompts.shot_prompt(s, in_english(c, look(c)), p["style"]) if kind == "shot" else
                                 prompts.video_prompt(s, in_english(c, look(c)), p["style"], job.get("level", "normal")))
            else:
                c = chars[t["character_id"]]
                desc = in_english(c, c["description"])
                job["prompt"] = (prompts.hero_prompt(desc, c["style"]) if kind == "hero"
                                 else prompts.view_prompt(t["view"], c["style"], desc))
        except Exception:  # anything gone or odd: keep the prompt made at submit time
            pass

    settings_file = store.root / "settings.json"

    def settings() -> dict:
        s = {"notify": True}
        if settings_file.exists():
            s.update(json.loads(settings_file.read_text()))
        return s

    def notify(title: str, body: str) -> None:
        """macOS notification with a soft sound, when the user has not turned it off."""
        if settings()["notify"]:
            subprocess.run(["osascript", "-e", f"display notification {json.dumps(body)} with title "
                            f"{json.dumps(title)} sound name \"Glass\""], timeout=10, capture_output=True)

    queue = JobQueue(store.root / "jobs.json", argv_for or (lambda j: engines.build(j, full_cfg)), on_done,
                     prepare=prepare, notify=notify)

    submit_lock = threading.RLock()  # busy-check + submit happen together (double clicks, parallel requests)

    @asynccontextmanager
    async def lifespan(app):
        lockf = open(store.root / ".lock", "w")
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lockf.close()
            raise RuntimeError("Story Studio เปิดอยู่แล้วในอีกหน้าต่างหนึ่ง")
        queue.start()
        yield
        queue.stop()
        lockf.close()

    app = FastAPI(title="Story Studio", lifespan=lifespan)
    app.state.translator = translator or Translator(full_cfg)
    app.state.queue, app.state.store = queue, store

    # ---------- helpers ----------
    def character(cid: str) -> dict:
        c = store.get("characters", cid)
        if not c:
            raise HTTPException(404, "ไม่พบตัวละคร")
        return c

    def editable(cid: str) -> dict:
        c = character(cid)
        if c["locked"]:
            raise HTTPException(409, "ตัวละครถูกล็อกแล้ว แก้ไขไม่ได้")
        return c

    def project(pid: str) -> dict:
        p = store.get("projects", pid)
        if not p:
            raise HTTPException(404, "ไม่พบโปรเจกต์")
        return p

    def free_output(folder: Path, stem: str, seed: int, ext: str = ".png") -> tuple[int, str]:
        taken = {j["output"] for j in queue.snapshot()["jobs"] if j["status"] in ("queued", "running")}
        while (folder / f"{stem}_s{seed}{ext}").exists() or str(folder / f"{stem}_s{seed}{ext}") in taken:
            seed += 1
        return seed, str(folder / f"{stem}_s{seed}{ext}")

    def submit(job: dict) -> dict:
        try:  # validate now so the user sees a bad size before anything runs
            engines.build({**job, "refs": job.get("refs") or ["x"]}, full_cfg)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return queue.submit(job)

    def char_refs(c: dict) -> list[str]:
        refs = [store.abs(c["hero"])] + [store.abs(r) for r in c["refs"] if r != c["hero"]]
        return refs[:3]

    def edit_engine(body: dict) -> str:
        e = body.get("engine") or full_cfg["edit_engine"]
        if e not in engines.EDIT_ENGINES:
            raise HTTPException(400, "ไม่รู้จักโมเดลที่เลือก")
        return e

    def view_job(c: dict, view: str, seed: int, engine: str) -> dict:
        folder = store.root / "characters" / c["id"] / "sheet"
        seed, out = free_output(folder, view, seed)
        refs = char_refs(c)
        if view == "back":
            full = c["views"].get("full")
            refs = refs[:2] + [str(folder / f"full_s{c['_full_seed']}.png") if "_full_seed" in c else store.abs(full)]
        if view == "back":
            engine = "flux2"  # FLUX 3 returns the full-body ref unchanged (still facing front); FLUX.2 turns her around
        return {"engine": engine, "prompt": prompts.view_prompt(view, c["style"], c["description"]), "seed": seed,
                "width": VIEW_SIZE[0], "height": VIEW_SIZE[1], "refs": refs, "output": out,
                "label": f"{c['name']} · {VIEW_LABELS[view]}",
                "target": {"kind": "view", "character_id": c["id"], "view": view, "hero": c["hero"]}}

    def shot_job(p: dict, s: dict, seed: int, engine: str) -> dict:
        c = character(s["character_id"])
        if not c["locked"]:
            raise HTTPException(400, f"ล็อกตัวละคร {c['name']} ก่อนสร้างช็อต")
        sheet = {"hero": store.abs(c["hero"]), **{k: store.abs(v) for k, v in c["views"].items()}}
        folder = store.root / "projects" / p["id"] / "shots" / s["id"]
        seed, out = free_output(folder, "key", seed)
        identity = c.get("identity") or c["name"]
        n = p["shots"].index(s) + 1
        w, h = SHOT_SIZE if p.get("aspect", "16:9") == "16:9" else SHOT_SIZE[::-1]
        return {"engine": engine, "prompt": prompts.shot_prompt(s, identity, p["style"]), "seed": seed,
                "width": w, "height": h, "refs": prompts.select_refs(s["size"], sheet),
                "output": out, "label": f"ช็อต {n} · {prompts.SIZES[s['size']][0]}",
                "target": {"kind": "shot", "project_id": p["id"], "shot_id": s["id"]}}

    # ---------- meta / queue ----------
    @app.get("/api/meta")
    def meta():
        return {"sizes": {k: v[0] for k, v in prompts.SIZES.items()},
                "lighting": {k: v[0] for k, v in prompts.LIGHTING.items()},
                "styles": prompts.STYLE_LABELS, "views": VIEW_LABELS,
                "edit_engines": engines.EDIT_ENGINES, "edit_engine": full_cfg["edit_engine"],
                "cameras": {k: v[0] for k, v in prompts.CAMERAS.items()},
                "levels": {k: v[0] for k, v in prompts.LEVELS.items()},
                "qualities": {k: {"label": v[3], "frames": v[2], "size": [v[0], v[1]]} for k, v in QUALITY.items()}}

    @app.get("/api/queue")
    def get_queue():
        return queue.snapshot()

    @app.delete("/api/jobs")
    def cancel_everything():
        return {"cancelled": queue.cancel_all()}

    @app.get("/api/settings")
    def get_settings():
        return settings()

    @app.put("/api/settings")
    def put_settings(body: dict = Body(...)):
        s = settings()
        if "notify" in body:
            s["notify"] = bool(body["notify"])
        settings_file.write_text(json.dumps(s))
        return s

    @app.delete("/api/jobs/{jid}")
    def cancel(jid: str):
        if not queue.cancel(jid):
            raise HTTPException(404, "ไม่พบงานที่ยกเลิกได้")
        return {"ok": True}

    # ---------- characters ----------
    @app.get("/api/characters")
    def list_characters():
        return store.list("characters")

    @app.get("/api/characters/{cid}")
    def get_character(cid: str):
        return character(cid)

    @app.post("/api/characters")
    def new_character(body: dict = Body(...)):
        name = (body.get("name") or "").strip()
        if not name or body.get("style") not in prompts.STYLE:
            raise HTTPException(400, "ต้องใส่ชื่อและเลือกสไตล์")
        return store.new("characters", name=name, style=body["style"],
                         description=(body.get("description") or "").strip(), identity="", hero=None,
                         hero_candidates=[], views={}, view_seeds={}, refs=[], locked=False)

    @app.post("/api/characters/{cid}/refs")
    async def upload_refs(cid: str, files: list[UploadFile]):
        c = editable(cid)
        if not 1 <= len(files) <= 3:
            raise HTTPException(400, "ใส่รูปอ้างอิง 1-3 รูป")
        folder = store.root / "characters" / cid / "refs"
        folder.mkdir(parents=True, exist_ok=True)
        rels = []
        for i, f in enumerate(files, 1):
            ext = Path(f.filename or "x.png").suffix.lower() or ".png"
            dest = folder / f"ref{i}_{uuid.uuid4().hex[:4]}{ext}"
            dest.write_bytes(await f.read())
            rels.append(store.rel(str(dest)))

        def setrefs(ch):
            ch["refs"] = rels
            ch["hero"] = rels[0]
            ch["hero_candidates"] = list(rels)
        return store.update("characters", c["id"], setrefs)

    @app.post("/api/characters/{cid}/hero")
    def make_hero(cid: str, body: dict = Body(default={})):
        with submit_lock:
            c = editable(cid)
            if not c["description"]:
                raise HTTPException(400, "พิมพ์คำบรรยายตัวละครก่อน")
            count = max(1, min(int(body.get("count", 4)), 8))
            base = int(body.get("seed") or random.randint(1, 99_999))
            folder = store.root / "characters" / cid / "hero"
            jobs = []
            for i in range(count):
                seed, out = free_output(folder, "hero", base + i)
                jobs.append(submit({"engine": "zimage", "prompt": prompts.hero_prompt(c["description"], c["style"]),
                                    "seed": seed, "width": HERO_SIZE[0], "height": HERO_SIZE[1], "output": out,
                                    "label": f"{c['name']} · หน้าตัวละคร {i + 1}",
                                    "target": {"kind": "hero", "character_id": cid}}))
            return {"jobs": jobs}

    @app.put("/api/characters/{cid}/hero")
    def pick_hero(cid: str, body: dict = Body(...)):
        c = editable(cid)
        if body.get("path") not in c["hero_candidates"]:
            raise HTTPException(400, "เลือกจากภาพที่สร้างไว้เท่านั้น")
        return store.update("characters", cid, lambda ch: ch.update(hero=body["path"], views={}, view_seeds={}))

    @app.post("/api/characters/{cid}/sheet")
    def make_sheet(cid: str, body: dict = Body(default={})):
        with submit_lock:
            c = editable(cid)
            engine = edit_engine(body)
            if not c["hero"]:
                raise HTTPException(400, "เลือกหน้าตัวละครก่อน")
            seed = int(body.get("seed") or SHEET_SEED)
            jobs = []
            for view in prompts.VIEW_ORDER:
                j = view_job(c, view, seed, engine)
                if view == "full":
                    c["_full_seed"] = j["seed"]  # back view references the full body being made now
                jobs.append(submit(j))
            return {"jobs": jobs}

    @app.post("/api/characters/{cid}/views/{view}/reroll")
    def reroll_view(cid: str, view: str, body: dict = Body(default={})):
        with submit_lock:
            c = editable(cid)
            engine = edit_engine(body)
            if view not in prompts.VIEWS:
                raise HTTPException(400, "ไม่รู้จักมุมนี้")
            if view == "back" and "full" not in c["views"]:
                raise HTTPException(400, "ต้องมีภาพเต็มตัวก่อน")
            if not c["hero"]:
                raise HTTPException(400, "เลือกหน้าตัวละครก่อน")
            return {"jobs": [submit(view_job(c, view, int(body.get("seed") or random.randint(1, 99_999)), engine))]}

    @app.put("/api/characters/{cid}/english")
    def set_english(cid: str, body: dict = Body(...)):
        """English look text for the image models; allowed after locking (only new images use it)."""
        c = character(cid)
        text, en = look(c), (body.get("english") or "").strip()

        def put(ch):
            ch["en"] = {text: en} if en else {}
        return store.update("characters", cid, put)

    @app.post("/api/characters/{cid}/lock")
    def lock(cid: str):
        c = editable(cid)
        if any((j.get("target") or {}).get("character_id") == cid for j in queue.snapshot()["jobs"]
               if j["status"] in ("queued", "running")):
            raise HTTPException(409, "รอให้ภาพของตัวละครนี้สร้างเสร็จก่อนล็อก")
        missing = [v for v in prompts.VIEW_ORDER if v not in c["views"]]
        if not c["hero"] or missing:
            raise HTTPException(400, "ต้องมีหน้าตัวละครและชุดต้นแบบครบ 4 มุมก่อนล็อก")
        return store.update("characters", cid, lambda ch: ch.update(
            locked=True, identity=ch["description"] or ch["name"]))

    # ---------- projects ----------
    @app.get("/api/projects")
    def list_projects():
        return store.list("projects")

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        return project(pid)

    @app.post("/api/projects")
    def new_project(body: dict = Body(...)):
        if not (body.get("name") or "").strip() or body.get("style") not in prompts.STYLE:
            raise HTTPException(400, "ต้องใส่ชื่อและเลือกสไตล์")
        aspect = body.get("aspect") or "16:9"
        if aspect not in ("16:9", "9:16"):
            raise HTTPException(400, "สัดส่วนภาพต้องเป็น 16:9 หรือ 9:16")
        return store.new("projects", name=body["name"].strip(), style=body["style"], aspect=aspect, shots=[],
                         story={"idea": "", "character_ids": [], "n": 6}, draft=None, edit=dict(EDIT_DEFAULTS),
                         exports=[])

    @app.put("/api/projects/{pid}/shots")
    def put_shots(pid: str, shots: list[dict] = Body(...)):
        project(pid)
        for s in shots:
            if s.get("size") not in prompts.SIZES or s.get("lighting") not in prompts.LIGHTING:
                raise HTTPException(400, "ขนาดช็อตหรือแสงไม่ถูกต้อง")

        def merge(pr):  # runs under the store lock, so images finished meanwhile are kept
            old = {x["id"]: x for x in pr["shots"]}
            new = []
            for s in shots:
                prev = old.get(s.get("id") or "", {})
                desc = (s.get("description") or "").strip()
                extra = (s.get("extra") or "").strip()
                en = {**(prev.get("en") or {}), **(s.get("en") or {})}  # the client may send edited English
                keep = {k: v for k, v in prev.items() if k in ("takes", "take", "motion", "camera", "duration")}
                keep.update({k: s[k] for k in ("motion", "camera", "duration") if k in s})
                en = {k: v.strip() for k, v in en.items()
                      if k in (desc, extra, keep.get("motion")) and (v or "").strip()}
                new.append({**keep, "id": prev.get("id") or uuid.uuid4().hex[:6], "character_id": s["character_id"],
                            "size": s["size"], "description": desc, "lighting": s["lighting"],
                            "extra": extra, "en": en,
                            "candidates": prev.get("candidates", []), "chosen": prev.get("chosen"),
                            "warning": prompts.backlight_warning(desc + " " + (s.get("extra") or ""))})
            pr["shots"] = new
        return store.update("projects", pid, merge)

    def busy_shots() -> set[str]:
        return {j["target"]["shot_id"] for j in queue.snapshot()["jobs"]
                if j["status"] in ("queued", "running") and (j.get("target") or {}).get("kind") == "shot"}

    @app.post("/api/projects/{pid}/generate")
    def generate(pid: str, body: dict = Body(default={})):
        with submit_lock:
            p = project(pid)
            engine = edit_engine(body)
            count = max(1, min(int(body.get("count", 4)), 8))
            busy = busy_shots()
            todo = [s for s in p["shots"] if not s["candidates"] and s["id"] not in busy]
            planned = [(s, shot_job(p, s, SHOT_SEED, engine)) for s in todo]  # raises before queuing anything
            jobs = []
            for s, first in planned:
                for i in range(count):
                    jobs.append(submit(shot_job(p, s, SHOT_SEED + i, engine) if i else first))
            return {"jobs": jobs}

    @app.post("/api/projects/{pid}/shots/{sid}/reroll")
    def reroll_shot(pid: str, sid: str, body: dict = Body(default={})):
        with submit_lock:
            p = project(pid)
            engine = edit_engine(body)
            s = next((x for x in p["shots"] if x["id"] == sid), None)
            if not s:
                raise HTTPException(404, "ไม่พบช็อต")
            if "extra" in body:
                s["extra"] = (body["extra"] or "").strip()
                s["warning"] = prompts.backlight_warning(s["description"] + " " + s["extra"])

                def set_extra(pr):
                    for x in pr["shots"]:
                        if x["id"] == sid:
                            x.update(extra=s["extra"], warning=s["warning"])
                store.update("projects", pid, set_extra)
            count = max(1, min(int(body.get("count", 2)), 8))
            base = random.randint(1, 99_999)
            return {"jobs": [submit(shot_job(p, s, base + i, engine)) for i in range(count)]}

    @app.put("/api/projects/{pid}/shots/{sid}/pick")
    def pick_shot(pid: str, sid: str, body: dict = Body(...)):
        p = project(pid)
        s = next((x for x in p["shots"] if x["id"] == sid), None)
        if not s or body.get("path") not in s["candidates"]:
            raise HTTPException(400, "เลือกจากภาพที่สร้างไว้เท่านั้น")

        def pick(pr):
            for x in pr["shots"]:
                if x["id"] == sid:
                    x["chosen"] = body["path"]
        return store.update("projects", pid, pick)

    # ---------- story: the LLM splits an idea into shots ----------
    def shot_of(p: dict, sid: str) -> dict:
        s = next((x for x in p["shots"] if x["id"] == sid), None)
        if not s:
            raise HTTPException(404, "ไม่พบช็อต")
        return s

    def set_shot(pid: str, sid: str, **fields) -> dict:
        def put(pr):
            for x in pr["shots"]:
                if x["id"] == sid:
                    x.update(fields)
        return store.update("projects", pid, put)

    @app.put("/api/projects/{pid}/story")
    def put_story(pid: str, body: dict = Body(...)):
        project(pid)
        cids = list(dict.fromkeys(body.get("character_ids") or []))
        for cid in cids:
            if not character(cid)["locked"]:
                raise HTTPException(400, f"ล็อกตัวละคร {character(cid)['name']} ก่อนใช้ในเรื่อง")
        n = max(1, min(int(body.get("n") or 4), 12))
        story = {"idea": (body.get("idea") or "").strip(), "character_ids": cids, "n": n}
        return store.update("projects", pid, lambda pr: pr.update(story=story))

    @app.post("/api/projects/{pid}/plan")
    def plan_all(pid: str):
        return plan(pid)

    def plan(pid: str, redo: dict | None = None):
        with submit_lock:
            p = project(pid)
            st = p.get("story") or {}
            if not st.get("idea") or not st.get("character_ids"):
                raise HTTPException(400, "เขียนเรื่องและเลือกตัวละครอย่างน้อย 1 ตัวก่อน")
            chars = [character(cid) for cid in st["character_ids"]]
            if any(not c["locked"] for c in chars):
                raise HTTPException(400, "ใช้ได้เฉพาะตัวละครที่ล็อกแล้ว")
            if any(j.get("target", {}).get("kind") == "plan" and j["target"].get("project_id") == pid
                   for j in queue.snapshot()["jobs"] if j["status"] in ("queued", "running")):
                raise HTTPException(409, "กำลังวางช็อตอยู่แล้ว")
            folder = store.root / "projects" / pid / "story"
            folder.mkdir(parents=True, exist_ok=True)
            stem = time.strftime("plan_%Y%m%d-%H%M%S_") + uuid.uuid4().hex[:4]
            req = {"idea": st["idea"], "n": 1 if redo else st["n"], "aspect": p.get("aspect", "16:9"),
                   "characters": [{"name": c["name"], "look": in_english(c, look(c))} for c in chars]}
            src = folder / f"{stem}.in.json"
            src.write_text(json.dumps({"cfg": {k: full_cfg.get(k) for k in (
                "lms_bin", "llm_url", "translate_model", "plan_model")},
                "request": {**req, **({"redo": {k: v for k, v in redo.items() if k != "id"}} if redo else {})}},
                ensure_ascii=False))
            job = queue.submit({"engine": "plan", "input": str(src), "output": str(folder / f"{stem}.plan"),
                                "prompt": st["idea"], "seed": 0,
                                "label": f"{p['name']} · " + (f"ปรับช็อต {redo['index'] + 1} ด้วย AI" if redo
                                                              else "วางช็อตด้วย AI"),
                                "target": {"kind": "plan", "project_id": pid, "redo": redo["id"] if redo else None,
                                           "names": {c["name"]: c["id"] for c in chars}}})
            return {"job": job}

    @app.put("/api/projects/{pid}/draft")
    def put_draft(pid: str, draft: list[dict] = Body(...)):
        project(pid)
        for d in draft:
            if d.get("size") not in prompts.SIZES or d.get("lighting") not in prompts.LIGHTING \
                    or d.get("camera", "static") not in prompts.CAMERAS:
                raise HTTPException(400, "ข้อมูลช็อตไม่ถูกต้อง")
        for d in draft:
            d["id"] = str(d.get("id") or uuid.uuid4().hex[:6])
        return store.update("projects", pid, lambda pr: pr.update(draft=draft or None))

    @app.get("/api/projects/{pid}/draft/prompts")
    def draft_prompts(pid: str):
        """The full English prompts the image model will get: the character's look comes from the locked
        character (same text in every shot), the scene from the card."""
        p = project(pid)
        out = []
        for d in p.get("draft") or []:
            c = store.get("characters", d["character_id"]) or {"name": "?", "description": ""}
            ident = in_english(c, look(c)) if c.get("description") or c.get("identity") else c["name"]
            desc = (d.get("description") or "").strip()
            shot = {**d, "extra": "", "en": {desc: d["en"]} if d.get("en") else {}}
            out.append({"id": d.get("id"), "identity": ident.strip().rstrip("."),
                        "prompt": prompts.shot_prompt(shot, ident, p["style"])})
        return out

    @app.post("/api/projects/{pid}/draft/{did}/redo")
    def redo_draft(pid: str, did: str, body: dict = Body(default={})):
        p = project(pid)
        draft = p.get("draft") or []
        i = next((k for k, d in enumerate(draft) if d.get("id") == did), None)
        if i is None:
            raise HTTPException(404, "ไม่พบช็อตนี้")
        return plan(pid, redo={"index": i, "context": [d.get("description", "") for d in draft],
                               "note": (body.get("note") or "").strip(), "id": did})

    @app.post("/api/projects/{pid}/plan/apply")
    def apply_plan(pid: str):
        p = project(pid)
        if not p.get("draft"):
            raise HTTPException(400, "ยังไม่มีช็อตจาก AI")
        shots = []
        for d in p["draft"]:
            desc = (d.get("description") or "").strip()
            en = {desc: d["en"]} if d.get("en") and has_thai(desc) else {}
            shots.append({"id": uuid.uuid4().hex[:6], "character_id": d["character_id"], "size": d["size"],
                          "description": desc, "lighting": d["lighting"], "extra": "", "en": en,
                          "candidates": [], "chosen": None, "warning": prompts.backlight_warning(desc),
                          "camera": d.get("camera", "static"), "motion": d.get("motion", ""),
                          "duration": d.get("duration", 4), "takes": [], "take": None})
        return store.update("projects", pid, lambda pr: pr.update(shots=shots, draft=None))

    # ---------- video: LTX makes each chosen keyframe move ----------
    def video_job(p: dict, s: dict, quality: str, level: str, seed: int, end_shot: str | None) -> dict:
        n_shot = p["shots"].index(s) + 1
        if not s.get("chosen"):
            raise HTTPException(400, f"เลือกภาพของช็อต {n_shot} ในสตอรีบอร์ดก่อน")
        if quality not in QUALITY or level not in prompts.LEVELS:
            raise HTTPException(400, "คุณภาพหรือระดับการเคลื่อนไหวไม่ถูกต้อง")
        w, h, _, qlabel = QUALITY[quality]
        frames = frames_for(s.get("duration"), quality)
        if p.get("aspect") == "9:16":
            w, h = h, w
        c = character(s["character_id"])
        folder = store.root / "projects" / p["id"] / "shots" / s["id"]
        seed, out = free_output(folder, f"take_{quality}", seed, ".mp4")
        job = {"engine": "ltx", "prompt": prompts.video_prompt(s, c.get("identity") or c["name"], p["style"], level),
               "seed": seed, "width": w, "height": h, "frames": frames, "image": store.abs(s["chosen"]),
               "output": out, "quality": quality, "level": level, "label": f"ช็อต {n_shot} · วิดีโอ{qlabel}",
               "target": {"kind": "take", "project_id": p["id"], "shot_id": s["id"]}}
        if end_shot:
            other = shot_of(p, end_shot)
            if not other.get("chosen"):
                raise HTTPException(400, "ช็อตที่ใช้เป็นภาพจบยังไม่ได้เลือกภาพ")
            job["end_image"] = store.abs(other["chosen"])
        return job

    @app.post("/api/projects/{pid}/shots/{sid}/video")
    def make_video(pid: str, sid: str, body: dict = Body(default={})):
        with submit_lock:
            p = project(pid)
            s = shot_of(p, sid)
            count = max(1, min(int(body.get("count", 1)), 4))
            base = int(body.get("seed") or random.randint(1, 99_999))
            return {"jobs": [submit(video_job(p, s, body.get("quality", "draft"), body.get("level", "normal"),
                                              base + i, body.get("end_shot"))) for i in range(count)]}

    @app.post("/api/projects/{pid}/shots/{sid}/extend")
    def extend_video(pid: str, sid: str, body: dict = Body(...)):
        with submit_lock:
            p = project(pid)
            s = shot_of(p, sid)
            take = next((t for t in s.get("takes", []) if t["path"] == body.get("path")), None)
            if not take:
                raise HTTPException(400, "เลือกจากวิดีโอที่สร้างไว้เท่านั้น")
            job = video_job(p, s, take["quality"], take.get("level", "normal"), random.randint(1, 99_999), None)
            folder = Path(job["output"]).parent
            seed, out = free_output(folder, f"take_{take['quality']}_long", job["seed"], ".mp4")
            job.update(engine="extend", video=store.abs(take["path"]), extend_frames=EXTEND_LATENTS, seed=seed,
                       output=out, frames=take["frames"] + 8 * EXTEND_LATENTS,
                       label=job["label"] + " · ต่อให้ยาวขึ้น",
                       target={**job["target"], "extend": take["path"]})
            job.pop("image", None)
            return {"jobs": [submit(job)]}

    @app.put("/api/projects/{pid}/shots/{sid}/take")
    def pick_take(pid: str, sid: str, body: dict = Body(...)):
        s = shot_of(project(pid), sid)
        if body.get("path") not in [t["path"] for t in s.get("takes", [])]:
            raise HTTPException(400, "เลือกจากวิดีโอที่สร้างไว้เท่านั้น")
        return set_shot(pid, sid, take=body["path"])

    @app.put("/api/projects/{pid}/shots/{sid}/motion")
    def put_motion(pid: str, sid: str, body: dict = Body(...)):
        shot_of(project(pid), sid)
        cam = body.get("camera", "static")
        if cam not in prompts.CAMERAS:
            raise HTTPException(400, "ไม่รู้จักการเคลื่อนกล้องนี้")
        return set_shot(pid, sid, motion=(body.get("motion") or "").strip(), camera=cam)

    # ---------- edit + export ----------
    @app.put("/api/projects/{pid}/edit")
    def put_edit(pid: str, body: dict = Body(...)):
        project(pid)
        e = {k: body[k] for k in EDIT_DEFAULTS if k in body and k != "music"}
        if "xfade" in e:
            e["xfade"] = max(0.0, min(float(e["xfade"]), 2.0))
        if "music_vol" in e:
            e["music_vol"] = max(0.0, min(float(e["music_vol"]), 1.5))
        if "trims" in e:
            try:
                e["trims"] = {str(k): [max(0.0, float(v[0] or 0)), (float(v[1]) if v[1] else None)]
                              for k, v in (e["trims"] or {}).items()}
            except (AttributeError, TypeError, ValueError, IndexError):
                raise HTTPException(400, "ช่วงตัดคลิปไม่ถูกต้อง")
            for v in e["trims"].values():
                if v[1] is not None and v[1] <= v[0] + 0.1:
                    v[1] = None  # an end before the start means "to the end of the clip"
        if not isinstance(e.get("subs", {}), dict) or not isinstance(e.get("order", []), list):
            raise HTTPException(400, "ข้อมูลตัดต่อไม่ถูกต้อง")
        if body.get("music") is None and "music" in body:
            e["music"] = None
        return store.update("projects", pid, lambda pr: pr.update(edit={**EDIT_DEFAULTS, **pr.get("edit", {}), **e}))

    @app.post("/api/projects/{pid}/music")
    async def upload_music(pid: str, file: UploadFile):
        project(pid)
        ext = Path(file.filename or "x.mp3").suffix.lower()
        if ext not in (".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"):
            raise HTTPException(400, "ใช้ไฟล์เพลง .mp3 .m4a .wav .aac .flac หรือ .ogg")
        folder = store.root / "projects" / pid / "music"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"music_{uuid.uuid4().hex[:6]}{ext}"
        dest.write_bytes(await file.read())
        rel = store.rel(str(dest))
        return store.update("projects", pid, lambda pr: pr.update(
            edit={**EDIT_DEFAULTS, **pr.get("edit", {}), "music": rel}))

    def sidecar_of(path: str) -> dict:
        f = Path(store.abs(path)).with_suffix(".json")
        return json.loads(f.read_text()) if f.exists() else {}

    @app.post("/api/projects/{pid}/export")
    def export(pid: str):
        with submit_lock:
            p = project(pid)
            if not p["shots"]:
                raise HTTPException(400, "ยังไม่มีช็อต")
            if any((j.get("target") or {}).get("kind") == "export" and j["target"].get("project_id") == pid
                   for j in queue.snapshot()["jobs"] if j["status"] in ("queued", "running")):
                raise HTTPException(409, "กำลังส่งออกเรื่องนี้อยู่แล้ว")
            e = {**EDIT_DEFAULTS, **(p.get("edit") or {})}
            ids = [s["id"] for s in p["shots"]]
            order = [i for i in e["order"] if i in ids] + [i for i in ids if i not in e["order"]]
            clips, subs, stills, prov, needles = [], [], [], [], []
            big = False
            stamp = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
            root = store.root / "projects" / pid / "exports"
            folder = root / stamp
            name = re.sub(r"[^\w\u0e00-\u0e7f -]", "", p["name"]).strip() or "story"
            for sid in order:
                s = shot_of(p, sid)
                n = ids.index(sid) + 1
                if not s.get("take") or not Path(store.abs(s["take"])).exists():
                    raise HTTPException(400, f"ช็อต {n}: ยังไม่ได้เลือกวิดีโอ ไปที่ขั้นวิดีโอก่อน")
                take = next((t for t in s.get("takes", []) if t["path"] == s["take"]), {})
                big = big or take.get("quality") == "final"
                trim = (e["trims"] or {}).get(sid) or [0, None]
                clips.append({"shot": n, "path": store.abs(s["take"]), "start": trim[0] or 0, "end": trim[1]})
                subs.append((e["subs"] or {}).get(sid, ""))
                if s.get("chosen"):
                    stills.append({"src": store.abs(s["chosen"]), "dst": str(folder / "stills" / f"shot{n}.png")})
                tside, kside = sidecar_of(s["take"]), sidecar_of(s["chosen"]) if s.get("chosen") else {}
                needles += [x[:24] for x in (tside.get("prompt"), kside.get("prompt")) if x and len(x) >= 12]
                prov.append({"shot": n, "description": s["description"], "en": s.get("en"), "motion": s.get("motion"),
                             "camera": s.get("camera"), "keyframe": {"path": s.get("chosen"), **kside},
                             "take": {"path": s["take"], **take, **tside}, "trim": trim, "subtitle": subs[-1]})
            w, h = (768, 448) if big else (512, 320)
            if p.get("aspect") == "9:16":
                w, h = h, w
            out = folder / f"{name}.mp4"
            spec = {"clips": clips, "xfade": e["xfade"], "subs": subs, "burn": e["burn"],
                    "music": store.abs(e["music"]) if e.get("music") else None, "music_vol": e["music_vol"],
                    "keep_audio": e["keep_audio"], "strip": e["strip"], "width": w, "height": h,
                    "output": str(out), "srt": str(folder / f"{name}.srt"), "stills": stills,
                    "needles": needles + [str(Path.home())]}
            root.mkdir(parents=True, exist_ok=True)
            spec_file, prov_file = root / f"{stamp}.spec.json", root / f"{stamp}.provenance.json"
            spec_file.write_text(json.dumps(spec, ensure_ascii=False, indent=2))
            prov_file.write_text(json.dumps({"project": p["name"], "created": stamp, "edit": e, "size": [w, h],
                                             "shots": prov}, ensure_ascii=False, indent=2))
            job = queue.submit({"engine": "export", "input": str(spec_file), "output": str(out),
                                "provenance": str(prov_file), "prompt": "", "seed": 0, "sidecar": False,
                                "label": f"{p['name']} · ส่งออกวิดีโอ",
                                "target": {"kind": "export", "project_id": pid}})
            return {"job": job}

    @app.post("/api/projects/{pid}/reveal")
    def reveal(pid: str, body: dict = Body(...)):
        """Show an exported file in Finder."""
        project(pid)
        path = Path(store.abs(body.get("path") or ""))
        if not path.exists() or store.root.resolve() not in path.resolve().parents:
            raise HTTPException(404, "ไม่พบไฟล์")
        subprocess.run(["open", "-R", str(path)], timeout=10)
        return {"ok": True}

    # ---------- live status ----------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        try:
            while True:
                vm = psutil.virtual_memory()
                await sock.send_json({"queue": queue.snapshot(), "rev": store.rev,
                                      "ram": {"used_gb": round((vm.total - vm.available) / 2**30, 1),
                                              "total_gb": round(vm.total / 2**30, 1)}})
                await asyncio.sleep(1)
        except (WebSocketDisconnect, RuntimeError):
            pass

    app.mount("/files", StaticFiles(directory=store.root), name="files")
    dist = Path(ui_dir) if ui_dir else APP_DIR / "frontend" / "dist"
    if dist.exists():
        app.mount("/", NoCacheHTML(directory=dist, html=True), name="ui")
    return app


class NoCacheHTML(StaticFiles):
    """The page itself is always revalidated so an updated app shows up on reload (assets are hashed)."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if resp.media_type == "text/html":
            resp.headers["Cache-Control"] = "no-cache"
        return resp


VIEW_LABELS = {"threeq": "หันเฉียง", "side": "ด้านข้าง", "full": "เต็มตัว", "back": "ด้านหลัง"}
