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

from . import config, engines, prompts, setup, voice
from .translate import Translator, has_thai
from .jobs import JobQueue
from .store import Store

APP_DIR = Path(__file__).resolve().parents[2]
HERO_SIZE, VIEW_SIZE, SHOT_SIZE = (1024, 1024), (768, 1024), (1024, 576)
LANGS = {"th": "ไทย", "en": "อังกฤษ", "ja": "ญี่ปุ่น", "zh": "จีน"}
VOICE_PRESETS = {  # VoxCPM2 voice design reads English descriptions
    "หญิงสาว อบอุ่น": "A warm, clear young adult female voice, calm and gentle storytelling",
    "หญิง ผู้ใหญ่ สุขุม": "A mature female voice, low and composed, measured pace",
    "ชายหนุ่ม สดใส": "A bright, friendly young male voice, energetic and clear",
    "ชาย เสียงทุ้ม": "A deep, calm adult male narrator voice, slow and resonant",
    "เด็ก": "A cheerful child's voice, light and playful",
}
NARRATOR = VOICE_PRESETS["หญิงสาว อบอุ่น"]
HIGGS_EMOTIONS = ("affection", "amusement", "anger", "arousal", "awe", "bitterness", "confusion", "contemplation",
                  "contentment", "determination", "disgust", "elation", "enthusiasm", "fear", "helplessness",
                  "longing", "pride", "relief", "sadness", "shame", "surprise")
HIGGS_CREDIT = "This audio was created with Boson AI's Higgs Audio — https://www.boson.ai/higgs-audio"
PREVIEW_TEXT = {"th": "สวัสดี นี่คือเสียงของฉัน ยินดีที่ได้เล่าเรื่องนี้ให้ฟัง",
                "en": "Hello, this is my voice. I'm glad to tell you this story."}
QUALITY = {"draft": (512, 320, 49, "ร่าง"), "final": (768, 448, 97, "จริง")}  # 16:9; 9:16 swaps width and height
EXTEND_LATENTS = 6


def frames_for(seconds, quality: str) -> int:
    """LTX frame count (8k+1 at 24 fps) for a planned shot length; drafts stop at 4 s to stay quick."""
    lo, hi = (49, 193) if quality == "final" else (25, 97)
    n = 8 * round(float(seconds or 4) * 24 / 8) + 1
    return max(lo, min(n, hi))
  # ltx extend adds 8 frames per latent: 48 frames, 2 seconds
EDIT_DEFAULTS = {"higgs_credit": True, "order": [], "trims": {}, "xfade": 0.3, "subs": {}, "burn": True, "music": None, "music_vol": 0.25,
                 "keep_audio": True, "strip": True}
SHEET_SEED, SHOT_SEED = 201, 301


def create_default() -> FastAPI:
    h = config.home()
    if h:
        h.mkdir(parents=True, exist_ok=True)
    return create_app(config.load(h / "config.json", h) if h else config.load(APP_DIR / "config.json"))


def face_level(v: float | None) -> str:
    """Badge for a face score (SFace cosine). Calibrated on Phase 0, bake-off and storyboard images: the same
    generated character scored 0.32-0.86 against its hero, a different generated woman 0.15-0.53, so only the
    ends are trusted: good >= 0.6, off < 0.3; in between the score is shown for ranking only."""
    return "none" if v is None else "good" if v >= 0.6 else "check" if v >= 0.3 else "off"


def create_app(cfg: dict, argv_for: Callable[[dict], list[str]] | None = None,
               ui_dir: Path | None = None, translator=None, face_scorer=None, setup_get=None, tokens=None,
               setup_places=None, setup_run=None) -> FastAPI:
    store = Store(Path(cfg["data_dir"]))
    full_cfg = {**config.defaults(config.home()), **cfg}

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
        elif t.get("kind") == "voice_preview":
            if t.get("character_id"):
                store.update("characters", t["character_id"], lambda c: c.setdefault("voice", {}).update(
                    preview=rel, preview_text=job["prompt"]))
            else:
                store.update("projects", t["project_id"], lambda p: p.setdefault("narrator", {}).update(
                    preview=rel, preview_text=job["prompt"]))
        elif t.get("kind") == "line":
            take = {"path": rel, "seed": job["seed"], "seconds": voice.wav_seconds(job["output"]),
                    "engine": t.get("engine", "voxcpm"), "emotion": t.get("emotion")}

            def addl(p):
                for s in p["shots"]:
                    for ln in s.get("lines", []) if s["id"] == t["shot_id"] else []:
                        if ln["id"] == t["line_id"] and (ln["text"], ln["speaker"]) == (t.get("text", ln["text"]),
                                                                                    t.get("speaker", ln["speaker"])) \
                                and all(x["path"] != rel for x in ln.get("takes", [])):  # stale results are dropped
                            ln.setdefault("takes", []).append(take)
                            ln["take"] = ln.get("take") or rel
            store.update("projects", t["project_id"], addl)
        elif t.get("kind") == "export":
            store.update("projects", t["project_id"], lambda p: p.setdefault("exports", []).append(
                {"path": rel, "folder": store.rel(str(Path(job["output"]).parent)), "created": time.time()}))
        elif t.get("kind") == "shot":
            p0 = store.get("projects", t["project_id"])
            s0 = next((s for s in p0["shots"] if s["id"] == t["shot_id"]), None) if p0 else None
            v, fref = face_of(p0, s0, job["output"]) if s0 else (False, None)

            def adds(p):
                for s in p["shots"]:
                    if s["id"] == t["shot_id"] and rel not in s["candidates"]:
                        s["candidates"].append(rel)
                        s.setdefault("cand_at", {})[rel] = time.time()  # image history: when each image arrived
                        if v is not False:
                            if s.get("faces_ref") != fref:  # scores against an older reference are dropped
                                s["faces"], s["faces_ref"] = {}, fref
                            s.setdefault("faces", {})[rel] = v
            store.update("projects", t["project_id"], adds)

    def scorer():
        if face_scorer:
            return face_scorer
        d = full_cfg.get("face_models")
        if not d or not Path(d).exists():
            return None
        from . import face
        return lambda path, refs: face.score(path, refs, d)

    def face_refs(p: dict, s: dict) -> list[str] | None:
        """The images a shot's faces are compared with, or None when the shot is not scored (anime, no models)."""
        c = store.get("characters", s.get("character_id") or "")
        if not c or c.get("style") != "real" or p.get("style") != "real" or not scorer():
            return None
        refs = [x for x in (c.get("hero"), (c.get("views") or {}).get("threeq")) if x and Path(store.abs(x)).exists()]
        return refs or None

    def face_of(p: dict, s: dict, path: str):
        """(score, references) of one storyboard image; score False when the shot is not scored."""
        refs = face_refs(p, s)
        if not refs:
            return False, None
        try:
            return scorer()(path, [store.abs(r) for r in refs]), refs
        except Exception:  # a broken image or model never stops the storyboard
            return None, refs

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
                "qualities": {k: {"label": v[3], "frames": v[2], "size": [v[0], v[1]]} for k, v in QUALITY.items()},
                "langs": LANGS, "voice_presets": VOICE_PRESETS, "higgs_emotions": list(HIGGS_EMOTIONS),
                "tts_engines": {e: {"installed": installed(e)} for e in ("voxcpm", "higgs")}}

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
                         exports=[], narrator={"instruct": NARRATOR, "preview": None}, voice_engine="voxcpm")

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
                keep = {k: v for k, v in prev.items() if k in ("takes", "take", "motion", "camera", "duration", "lines", "cand_at")
                        or (k in ("faces", "faces_ref") and prev.get("character_id") == s["character_id"])}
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

    # ---------- voice-over (VoxCPM2) ----------
    def installed(engine: str) -> bool:
        return Path(full_cfg["higgs_model" if engine == "higgs" else "tts_model"]).exists()

    def tts_job(text: str, how: dict, folder: Path, stem: str, seed: int, label: str, target: dict,
                engine: str = "voxcpm") -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        seed, out = free_output(folder, stem, seed, ".wav")
        req = {"engine": engine, "model": full_cfg["higgs_model" if engine == "higgs" else "tts_model"],
               "text": text, "seed": seed, "output": out, **how}
        if engine == "higgs":
            req["whisper"] = full_cfg["whisper_model"]
        inp = Path(out).with_suffix(".in.json")
        inp.write_text(json.dumps(req, ensure_ascii=False))
        return queue.submit({"engine": "tts", "input": str(inp), "output": out, "prompt": text, "seed": seed,
                             "label": label, "target": target})

    def voice_of(p: dict, speaker: str, engine: str = "voxcpm") -> dict:
        """How a speaker sounds: the narrator's description, or a character's clip or description. Higgs cannot
        design voices, so it clones: the character's clip, or the sample VoxCPM2 made for a designed voice."""
        if engine == "higgs":
            v = (p.get("narrator") or {}) if speaker == "narrator" else (character(speaker).get("voice") or {})
            if speaker != "narrator" and v.get("mode") == "clone" and v.get("ref"):
                ref = Path(store.abs(v["ref"]))
                cache = ref.with_suffix(".txt")
                if cache.exists() and cache.read_text(encoding="utf-8").strip():
                    return {"ref_audio": str(ref), "ref_text": cache.read_text(encoding="utf-8").strip()}
                return {"ref_audio": str(ref), "transcript_cache": str(cache)}
            if not v.get("preview") or not Path(store.abs(v["preview"])).exists():
                who = "ผู้บรรยาย" if speaker == "narrator" else character(speaker)["name"]
                raise HTTPException(400, f"กด “ฟังตัวอย่าง” เสียง{who}ก่อน: Higgs ใช้ตัวอย่างนั้นเป็นต้นแบบเสียง")
            return {"ref_audio": store.abs(v["preview"]), "ref_text": v.get("preview_text") or PREVIEW_TEXT["th"]}
        if speaker == "narrator":
            return {"instruct": (p.get("narrator") or {}).get("instruct") or NARRATOR}
        v = character(speaker).get("voice") or {}
        if v.get("mode") == "clone" and v.get("ref"):
            return {"ref_audio": store.abs(v["ref"])}
        return {"instruct": v.get("instruct") or NARRATOR}

    @app.put("/api/characters/{cid}/voice")
    def put_voice(cid: str, body: dict = Body(...)):
        character(cid)
        mode = body.get("mode", "design")
        if mode not in ("design", "clone"):
            raise HTTPException(400, "เลือกได้ว่าออกแบบเสียงหรือโคลนจากคลิป")

        def put(c):
            v = c.setdefault("voice", {})
            ins = (body.get("instruct") or "").strip() if "instruct" in body else v.get("instruct")
            if (mode, ins) != (v.get("mode"), v.get("instruct")):  # the old sample no longer matches this voice
                v.update(preview=None, preview_text=None)
            v["mode"], v["instruct"] = mode, ins
        return store.update("characters", cid, put)

    @app.post("/api/characters/{cid}/voice/ref")
    async def upload_voice_ref(cid: str, file: UploadFile):
        character(cid)
        ext = Path(file.filename or "x.wav").suffix.lower()
        if ext not in (".wav", ".mp3", ".m4a", ".flac"):
            raise HTTPException(400, "ใช้คลิปเสียง .wav .mp3 .m4a หรือ .flac ยาวราว 10–30 วินาที")
        folder = store.root / "characters" / cid / "voice"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"ref_{uuid.uuid4().hex[:6]}{ext}"
        dest.write_bytes(await file.read())
        rel = store.rel(str(dest))
        return store.update("characters", cid, lambda c: c.setdefault("voice", {}).update(
            mode="clone", ref=rel, preview=None))

    @app.post("/api/characters/{cid}/voice/preview")
    def preview_voice(cid: str, body: dict = Body(default={})):
        c = character(cid)
        lang = body.get("lang") if body.get("lang") in PREVIEW_TEXT else "th"
        with submit_lock:
            return {"job": tts_job(PREVIEW_TEXT[lang], voice_of({}, cid), store.root / "characters" / cid / "voice",
                                   "preview", random.randint(1, 99_999), f"{c['name']} · ตัวอย่างเสียง",
                                   {"kind": "voice_preview", "character_id": cid})}

    @app.put("/api/projects/{pid}/narrator")
    def put_narrator(pid: str, body: dict = Body(...)):
        project(pid)
        ins = (body.get("instruct") or "").strip() or NARRATOR
        return store.update("projects", pid, lambda p: p.update(narrator={"instruct": ins, "preview": None}))

    @app.post("/api/projects/{pid}/faces")
    def rescore_faces(pid: str):
        """Score storyboard images made before the scorer existed (or before its models were installed)."""
        p = project(pid)
        todo = {}
        for s in p["shots"]:
            refs = face_refs(p, s)
            old = s.get("faces") if s.get("faces_ref") == refs else {}
            for rel in s["candidates"]:
                if refs and rel not in (old or {}):
                    todo[(s["id"], rel)] = face_of(p, s, store.abs(rel))

        def put(p):
            for s in p["shots"]:
                for rel in s["candidates"]:
                    v, refs = todo.get((s["id"], rel), (False, None))
                    if v is not False:
                        if s.get("faces_ref") != refs:
                            s["faces"], s["faces_ref"] = {}, refs
                        s.setdefault("faces", {})[rel] = v
        return store.update("projects", pid, put)

    @app.put("/api/projects/{pid}/voice_engine")
    def put_voice_engine(pid: str, body: dict = Body(...)):
        project(pid)
        e = body.get("engine")
        if e not in ("voxcpm", "higgs") or not installed(e):
            raise HTTPException(400, "เครื่องนี้ยังไม่ได้ติดตั้งโมเดลเสียงนี้" if e == "higgs" else "ไม่รู้จักโมเดลเสียงนี้")
        return store.update("projects", pid, lambda p: p.update(voice_engine=e))

    @app.post("/api/projects/{pid}/narrator/preview")
    def preview_narrator(pid: str, body: dict = Body(default={})):
        p = project(pid)
        lang = body.get("lang") if body.get("lang") in PREVIEW_TEXT else "th"
        with submit_lock:
            return {"job": tts_job(PREVIEW_TEXT[lang], voice_of(p, "narrator"), store.root / "projects" / pid / "voice",
                                   "narrator", random.randint(1, 99_999), f"{p['name']} · ตัวอย่างเสียงผู้บรรยาย",
                                   {"kind": "voice_preview", "project_id": pid})}

    @app.put("/api/projects/{pid}/shots/{sid}/lines")
    def put_lines(pid: str, sid: str, lines: list[dict] = Body(...)):
        shot_of(project(pid), sid)
        for ln in lines:
            sp = ln.get("speaker")
            if sp != "narrator" and not (isinstance(sp, str) and store.get("characters", sp)):
                raise HTTPException(400, "ผู้พูดต้องเป็นผู้บรรยายหรือตัวละคร")
            if ln.get("lang") not in LANGS:
                raise HTTPException(400, "ภาษาต้องเป็น ไทย อังกฤษ ญี่ปุ่น หรือจีน")
            if ln.get("engine") not in (None, "", "voxcpm", "higgs"):
                raise HTTPException(400, "ไม่รู้จักโมเดลเสียงนี้")
            if ln.get("emotion") not in (None, "") and ln.get("emotion") not in HIGGS_EMOTIONS:
                raise HTTPException(400, "ไม่รู้จักอารมณ์นี้")
            try:
                float(ln.get("offset") if ln.get("offset") is not None else 0)
            except (TypeError, ValueError):
                raise HTTPException(400, "จุดเริ่มของบทต้องเป็นตัวเลข (วินาที)")

        def put(pr):
            for s in pr["shots"]:
                if s["id"] != sid:
                    continue
                old = {x["id"]: x for x in s.get("lines", [])}
                new = []
                for ln in lines:
                    prev = old.get(ln.get("id") or "", {})
                    text = (ln.get("text") or "").strip()
                    same = prev.get("text") == text and prev.get("speaker") == ln["speaker"]
                    new.append({"id": prev.get("id") or uuid.uuid4().hex[:6], "speaker": ln["speaker"],
                                "lang": ln["lang"], "text": text, "engine": ln.get("engine") or None,
                                "emotion": ln.get("emotion") or None,
                                "offset": max(0.0, min(float(ln.get("offset") if ln.get("offset") is not None
                                                             else 0.3), 30.0)),
                                # a changed text or speaker makes the old takes wrong: start again
                                "takes": prev.get("takes", []) if same else [],
                                "take": prev.get("take") if same else None})
                s["lines"] = new
        return store.update("projects", pid, put)

    def line_job(p: dict, s: dict, ln: dict, seed: int) -> dict:
        if not ln["text"]:
            raise HTTPException(400, "บรรทัดนี้ยังไม่มีข้อความ")
        engine = ln.get("engine") or p.get("voice_engine") or "voxcpm"
        if not installed(engine):
            raise HTTPException(400, "เครื่องนี้ยังไม่ได้ติดตั้งโมเดลเสียง Higgs เลือก VoxCPM2 แทน" if engine == "higgs"
                                else "ไม่พบโมเดลเสียง VoxCPM2 ตรวจ tts_model ใน config.json")
        n = p["shots"].index(s) + 1
        who = "ผู้บรรยาย" if ln["speaker"] == "narrator" else character(ln["speaker"])["name"]
        emo = ln.get("emotion") if engine == "higgs" else None
        text = f"<|emotion:{emo}|>{ln['text']}" if emo else ln["text"]
        return tts_job(text, voice_of(p, ln["speaker"], engine),
                       store.root / "projects" / p["id"] / "shots" / s["id"], f"line_{ln['id']}", seed,
                       f"ช็อต {n} · เสียง{who}" + (" · Higgs" if engine == "higgs" else ""),
                       {"kind": "line", "project_id": p["id"], "shot_id": s["id"], "line_id": ln["id"],
                        "text": ln["text"], "speaker": ln["speaker"], "engine": engine, "emotion": emo}, engine)

    def line_of(s: dict, lid: str) -> dict:
        ln = next((x for x in s.get("lines", []) if x["id"] == lid), None)
        if not ln:
            raise HTTPException(404, "ไม่พบบรรทัดนี้")
        return ln

    @app.post("/api/projects/{pid}/shots/{sid}/lines/{lid}/voice")
    def make_line_voice(pid: str, sid: str, lid: str, body: dict = Body(default={})):
        with submit_lock:
            p = project(pid)
            s = shot_of(p, sid)
            ln = line_of(s, lid)
            count = max(1, min(int(body.get("count", 1)), 4))
            base = int(body.get("seed") or random.randint(1, 99_999))
            return {"jobs": [line_job(p, s, ln, base + i * 101) for i in range(count)]}

    @app.put("/api/projects/{pid}/shots/{sid}/lines/{lid}/take")
    def pick_line_take(pid: str, sid: str, lid: str, body: dict = Body(...)):
        ln = line_of(shot_of(project(pid), sid), lid)
        if body.get("path") not in [t["path"] for t in ln.get("takes", [])]:
            raise HTTPException(400, "เลือกจากเสียงที่สร้างไว้เท่านั้น")

        def put(pr):
            for s in pr["shots"]:
                for x in s.get("lines", []) if s["id"] == sid else []:
                    if x["id"] == lid:
                        x["take"] = body["path"]
        return store.update("projects", pid, put)

    @app.post("/api/projects/{pid}/voice")
    def voice_all(pid: str):
        """Every line that has text but no voice yet (and is not already being made)."""
        with submit_lock:
            p = project(pid)
            busy = {(j.get("target") or {}).get("line_id") for j in queue.snapshot()["jobs"]
                    if j["status"] in ("queued", "running")}
            return {"jobs": [line_job(p, s, ln, random.randint(1, 99_999)) for s in p["shots"]
                             for ln in s.get("lines", []) if ln["text"] and not ln.get("take") and ln["id"] not in busy
                             and (ln["speaker"] == "narrator" or store.get("characters", ln["speaker"]))]}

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
            clips, subs, stills, prov, needles, voices = [], [], [], [], [], []
            higgs_used = False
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
                for ln in s.get("lines", []):
                    if ln.get("take") and Path(store.abs(ln["take"])).exists():
                        voices.append({"path": store.abs(ln["take"]), "clip": len(clips), "offset": ln["offset"]})
                        t = next((x for x in ln.get("takes", []) if x["path"] == ln["take"]), {})
                        higgs_used = higgs_used or t.get("engine") == "higgs"
                clips.append({"shot": n, "path": store.abs(s["take"]), "start": trim[0] or 0, "end": trim[1]})
                subs.append((e["subs"] or {}).get(sid, ""))
                if s.get("chosen"):
                    stills.append({"src": store.abs(s["chosen"]), "dst": str(folder / "stills" / f"shot{n}.png")})
                tside, kside = sidecar_of(s["take"]), sidecar_of(s["chosen"]) if s.get("chosen") else {}
                needles += [x[:24] for x in (tside.get("prompt"), kside.get("prompt")) if x and len(x) >= 12]
                prov.append({"shot": n, "description": s["description"], "en": s.get("en"), "motion": s.get("motion"),
                             "camera": s.get("camera"), "keyframe": {"path": s.get("chosen"), **kside},
                             "lines": [{**{k: ln.get(k) for k in ("speaker", "lang", "text", "offset", "take")},
                                        "engine": next((x.get("engine", "voxcpm") for x in ln.get("takes", [])
                                                        if x["path"] == ln.get("take")), None)}
                                       for ln in s.get("lines", [])],
                             "take": {"path": s["take"], **take, **tside}, "trim": trim, "subtitle": subs[-1]})
            w, h = (768, 448) if big else (512, 320)
            if p.get("aspect") == "9:16":
                w, h = h, w
            out = folder / f"{name}.mp4"
            spec = {"clips": clips, "xfade": e["xfade"], "subs": subs, "burn": e["burn"],
                    "music": store.abs(e["music"]) if e.get("music") else None, "music_vol": e["music_vol"],
                    "keep_audio": e["keep_audio"], "strip": e["strip"], "width": w, "height": h,
                    "output": str(out), "srt": str(folder / f"{name}.srt"), "stills": stills, "voices": voices,
                    "credits": HIGGS_CREDIT if higgs_used and e.get("higgs_credit", True) else None,
                    "credits_file": str(folder / f"{name} - credits.txt"),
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

    home = cfg.get("home") or config.home()
    setup.routes(app, Path(home) if home else None, **({"get": setup_get} if setup_get else {}), tokens=tokens,
                 places=setup_places, **({"run": setup_run} if setup_run else {}), uv=cfg.get("uv", "uv"))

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
