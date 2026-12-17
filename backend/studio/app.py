"""FastAPI app: characters, storyboard, job queue, live status over WebSocket.

Run: uvicorn --factory studio.app:create_default --port 8790
"""
import asyncio
import fcntl
import json
import subprocess
import threading
import random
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
        if kind not in ("hero", "view", "shot"):
            return
        try:
            p = store.get("projects", t["project_id"]) if kind == "shot" else None
            cids = list(dict.fromkeys(s["character_id"] for s in p["shots"])) if p else [t["character_id"]]
            chars = {cid: store.get("characters", cid) for cid in cids}
            looks = [look(c) for c in chars.values() if c and has_thai(look(c)) and look(c) not in (c.get("en") or {})]
            todo = []
            if p:
                todo += [x for s in p["shots"] for x in (s["description"], s.get("extra", ""))
                         if has_thai(x) and x not in (s.get("en") or {})]
            got = app.state.translator.translate_many(todo, looks=looks) if todo or looks else {}
            if got:
                for cid, c in chars.items():
                    if c and look(c) in got:
                        chars[cid] = store.update("characters", cid,
                                                  lambda ch: ch.setdefault("en", {}).__setitem__(look(ch), got[look(ch)]))

                def keep(pr):
                    for s in pr["shots"]:
                        for x in (s["description"], s.get("extra", "")):
                            if x in got:
                                s.setdefault("en", {})[x] = got[x]
                if p:
                    p = store.update("projects", p["id"], keep)
            if kind == "shot":
                s = next(x for x in p["shots"] if x["id"] == t["shot_id"])
                c = chars[s["character_id"]]
                job["prompt"] = prompts.shot_prompt(s, in_english(c, look(c)), p["style"])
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

    def free_output(folder: Path, stem: str, seed: int) -> tuple[int, str]:
        taken = {j["output"] for j in queue.snapshot()["jobs"] if j["status"] in ("queued", "running")}
        while (folder / f"{stem}_s{seed}.png").exists() or str(folder / f"{stem}_s{seed}.png") in taken:
            seed += 1
        return seed, str(folder / f"{stem}_s{seed}.png")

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
        return {"engine": engine, "prompt": prompts.shot_prompt(s, identity, p["style"]), "seed": seed,
                "width": SHOT_SIZE[0], "height": SHOT_SIZE[1], "refs": prompts.select_refs(s["size"], sheet),
                "output": out, "label": f"ช็อต {n} · {prompts.SIZES[s['size']][0]}",
                "target": {"kind": "shot", "project_id": p["id"], "shot_id": s["id"]}}

    # ---------- meta / queue ----------
    @app.get("/api/meta")
    def meta():
        return {"sizes": {k: v[0] for k, v in prompts.SIZES.items()},
                "lighting": {k: v[0] for k, v in prompts.LIGHTING.items()},
                "styles": prompts.STYLE_LABELS, "views": VIEW_LABELS,
                "edit_engines": engines.EDIT_ENGINES, "edit_engine": full_cfg["edit_engine"]}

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
        return store.new("projects", name=body["name"].strip(), style=body["style"], shots=[])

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
                en = {k: v.strip() for k, v in en.items() if k in (desc, extra) and (v or "").strip()}
                new.append({"id": prev.get("id") or uuid.uuid4().hex[:6], "character_id": s["character_id"],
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
