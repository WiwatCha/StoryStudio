"""First-run setup of the installed app: which model packs exist, what is installed, and a resumable downloader.

Model weights are never shipped inside the .app: each model is fetched from its official source on the user's own
Mac, after the user has seen its licence. Gated models use the user's own Hugging Face token, kept in the macOS
Keychain and never written to a file, a log or an API response.
"""
import json
import os
import platform
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

DONE = ".complete"  # written into a model folder once every file of it is in place
APACHE = ("Apache-2.0", "https://www.apache.org/licenses/LICENSE-2.0")

# gb: size on disk once installed (measured on the development Mac). convert: quantized after download with
# mflux-save, so the download is larger than gb. verify: source repo still to be confirmed before release.
PACKS: list[dict] = [
    {"id": "base", "name": "ภาพนิ่ง", "required": True,
     "about": "สร้างตัวละครและวาดภาพทุกช็อต ต้องมีบัญชี Hugging Face และ token ของคุณเองสำหรับ FLUX 3",
     "models": [
         {"id": "zimage", "name": "Z-Image Turbo", "use": "ภาพต้นแบบตัวละคร", "repo": "Tongyi-MAI/Z-Image-Turbo",
          "gb": 5.5, "convert": "q4", "licence": APACHE[0], "licence_url": APACHE[1]},
         {"id": "flux3", "name": "FLUX 3 Image Klein", "use": "วาดช็อต หน้าเหมือนตัวละครที่สุด", "repo": "black-forest-labs/flux-3-image-klein",
          "gb": 9.2, "convert": "q8", "gated": True, "licence": "FLUX Kommunity License",
          "licence_url": "https://huggingface.co/black-forest-labs/flux-3-image-klein",
          "terms": "ต้องกดยอมรับเงื่อนไขบน Hugging Face เอง ตรวจเนื้อหาที่สร้าง และบอกผู้ชมว่าสร้างด้วย AI"},
         {"id": "face", "name": "YuNet + SFace (OpenCV Zoo)", "use": "ให้คะแนนความเหมือนของหน้า", "gb": 0.04,
          "urls": ["https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                   "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"],
          "licence": "MIT (YuNet) · Apache-2.0 (SFace)", "licence_url": "https://github.com/opencv/opencv_zoo"},
     ]},
    {"id": "fast", "name": "วาดเร็ว (FLUX.2 Klein 4B)", "required": False,
     "about": "ทางเลือกที่เร็วกว่าราว 2 เท่า หน้าเหมือนน้อยกว่า FLUX 3 ไม่ต้องใช้ token",
     "models": [
         {"id": "flux2", "name": "FLUX.2 Klein 4B", "use": "วาดช็อตแบบเร็ว", "repo": "black-forest-labs/FLUX.2-klein-4B",
          "gb": 4.3, "convert": "q4", "licence": APACHE[0], "licence_url": APACHE[1]}]},
    {"id": "video", "name": "วิดีโอ", "required": False,
     "about": "ทำให้แต่ละช็อตเคลื่อนไหว ใช้ RAM สูงสุดราว 16 GB",
     "models": [
         {"id": "ltx", "name": "LTX-2.3 (MLX q4)", "use": "ภาพนิ่ง → วิดีโอ", "repo": "dgrauet/ltx-2.3-mlx-q4",
          "gb": 19, "licence": "LTX-2 Community License", "licence_url": "https://huggingface.co/Lightricks/LTX-2.3",
          "terms": "ใช้เชิงพาณิชย์ได้ฟรีเมื่อรายได้ไม่เกิน 10 ล้านดอลลาร์ต่อปี ต้องบอกว่าเป็นเนื้อหาที่เครื่องสร้าง"}]},
    {"id": "voice", "name": "เสียงพากย์", "required": False,
     "about": "เสียงพูดไทย/อังกฤษ และฟังตรวจคำพูด",
     "models": [
         {"id": "voxcpm", "name": "VoxCPM2 8-bit", "use": "สร้างเสียงพูด", "repo": "mlx-community/VoxCPM2-8bit",
          "gb": 3.0, "licence": APACHE[0], "licence_url": APACHE[1],
          "terms": "ห้ามใช้เลียนเสียงบุคคลจริงโดยไม่ได้รับอนุญาต ระบุว่าเป็นเสียงที่สร้างด้วย AI"},
         {"id": "whisper", "name": "Whisper large-v3-turbo", "use": "ฟังตรวจเสียงที่สร้าง", "repo": "mlx-community/whisper-large-v3-turbo",
          "gb": 1.5, "licence": "MIT", "licence_url": "https://huggingface.co/openai/whisper-large-v3-turbo"}]},
]

DIRS = {"zimage": "z-image-turbo", "flux2": "flux2-klein-4b", "flux3": "flux3-klein", "face": "face",
        "ltx": "ltx-2.3", "voxcpm": "voxcpm2-8bit", "whisper": "whisper-large-v3-turbo"}


class NeedsLogin(Exception):
    """A gated model: the user must accept its terms on Hugging Face and give the app their own token."""


def pack(pid: str) -> dict:
    return next(p for p in PACKS if p["id"] == pid)


def model_dir(home: Path, mid: str) -> Path:
    return Path(home) / "models" / DIRS[mid]


# What a finished copy of each model holds; mflux folders must also name the model's own repo.
CHECK = {"zimage": ["mflux_model.json", "transformer"], "flux2": ["mflux_model.json", "transformer"],
         "flux3": ["mflux_model.json", "transformer"], "face": ["face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"],
         "ltx": ["config.json", "connector.safetensors", "transformer-distilled.safetensors", "vae_decoder.safetensors"],
         "voxcpm": ["config.json", "model.safetensors"], "whisper": ["config.json", "weights.safetensors"]}
DEV_KEYS = {"zimage": "zimage_model", "flux2": "flux2_model", "flux3": "flux3_model", "face": "face_models",
            "ltx": "ltx_model", "voxcpm": "tts_model", "whisper": "whisper_model"}


def _model(mid: str) -> dict:
    return next(m for p in PACKS for m in p["models"] if m["id"] == mid)


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def verify(mid: str, path: Path) -> tuple[bool, str]:
    """Whether `path` holds a finished copy of model `mid`: its files, its repo (mflux folders) and most of its size."""
    path, m = Path(path), _model(mid)
    missing = [f for f in CHECK[mid] if not (path / f).exists()]
    if missing:
        return False, f"ไม่พบ {', '.join(missing)}"
    if (path / "mflux_model.json").exists() and m["repo"] not in (path / "mflux_model.json").read_text():
        return False, f"เป็นโมเดลอื่น ไม่ใช่ {m['name']}"
    gb = _size(path) / 2**30
    if gb < 0.8 * m["gb"]:
        return False, f"ไฟล์ไม่ครบ: มี {gb:.1f} GB ควรมีราว {m['gb']} GB"
    return True, ""


def default_places(cache: Path = Path.home() / ".cache" / "huggingface" / "hub", dev: dict | None = None) -> dict[str, list[Path]]:
    """Where a model may already be on this Mac: the source-checkout paths, then the Hugging Face cache
    (models used as downloaded, not ones converted by mflux)."""
    if dev is None:
        from . import config
        dev = config.defaults()
    out: dict[str, list[Path]] = {}
    for mid, key in DEV_KEYS.items():
        m = _model(mid)
        out[mid] = [Path(dev[key])] if dev.get(key) else []
        if m.get("repo") and not m.get("convert"):
            out[mid] += sorted((Path(cache) / f"models--{m['repo'].replace('/', '--')}" / "snapshots").glob("*"))
    return out


def find(home: Path, places: dict[str, list[Path]]) -> dict[str, str]:
    """Models not installed yet that are already on this Mac in a finished copy."""
    out = {}
    for mid, paths in places.items():
        if mid not in DIRS:
            continue
        if _installed(home, mid):
            continue
        for p in paths:
            if p.is_dir() and verify(mid, p)[0]:
                out[mid] = str(p)
                break
    return out


def adopt(home: Path, mid: str, path: Path) -> None:
    """Use a model where it already is: a link from the app's model folder. Nothing is copied, and nothing is
    written into the user's folder."""
    ok, why = verify(mid, path)
    if not ok:
        raise ValueError(why)
    d = model_dir(home, mid)
    if d.is_symlink():
        d.unlink()
    elif d.exists():
        raise ValueError("มีการดาวน์โหลดค้างอยู่ในโฟลเดอร์ของแอป")
    d.parent.mkdir(parents=True, exist_ok=True)
    d.symlink_to(Path(path).resolve(), target_is_directory=True)


# Model runtimes: one Python env each, at the versions this app was tested with.
ENGINES = {
    "image": {"name": "ตัววาดภาพ (mflux)", "pkg": "mflux", "version": "0.24.0", "install": ["mflux==0.24.0"],
              "dev": "ECHOES of LUMEN Asset (M1)/zimg-env"},
    "video": {"name": "ตัวทำวิดีโอ (ltx-2-mlx)", "pkg": "ltx_pipelines_mlx", "version": "0.18.0",
              "install": ["ltx-core-mlx @ git+https://github.com/dgrauet/ltx-2-mlx@fb838fbdde30b8f93b6bdf27099528946181c524#subdirectory=packages/ltx-core-mlx",
                          "ltx-pipelines-mlx @ git+https://github.com/dgrauet/ltx-2-mlx@fb838fbdde30b8f93b6bdf27099528946181c524#subdirectory=packages/ltx-pipelines-mlx"],
              "dev": "MLX-VIDEO/ltx-2-mlx/.venv"},
    "voice": {"name": "ตัวทำเสียง (mlx-audio)", "pkg": "mlx_audio", "version": "0.6.12", "install": ["mlx-audio==0.6.12"],
              "dev": "StoryStudio-TTS/.venv"},
}
PACK_ENGINE = {"base": "image", "fast": "image", "video": "video", "voice": "voice"}


def engine_version(env: Path, pkg: str) -> str | None:
    for d in Path(env).glob(f"lib/python3*/site-packages/{pkg}-*.dist-info"):
        return d.name[len(pkg) + 1:-len(".dist-info")]
    return None


def engine_places(downloads: Path = Path.home() / "Downloads") -> dict[str, list[Path]]:
    return {eid: [downloads / e["dev"]] for eid, e in ENGINES.items()}


def find_engines(home: Path, places: dict[str, list[Path]]) -> dict[str, str]:
    """Runtimes not set up yet that are on this Mac at the tested version."""
    out = {}
    for eid, paths in places.items():
        if eid not in ENGINES or engine_ok(home, eid):
            continue
        for p in paths:
            if engine_version(p, ENGINES[eid]["pkg"]) == ENGINES[eid]["version"]:
                out[eid] = str(p)
                break
    return out


def engine_dir(home: Path, eid: str) -> Path:
    return Path(home) / "engines" / eid


def engine_ok(home: Path, eid: str) -> bool:
    return engine_version(engine_dir(home, eid), ENGINES[eid]["pkg"]) == ENGINES[eid]["version"]


def adopt_engine(home: Path, eid: str, env: Path) -> None:
    if engine_version(env, ENGINES[eid]["pkg"]) != ENGINES[eid]["version"]:
        raise ValueError(f"ต้องเป็น {ENGINES[eid]['pkg']} {ENGINES[eid]['version']}")
    d = engine_dir(home, eid)
    if d.is_symlink():
        d.unlink()
    elif d.exists():
        shutil.rmtree(d)  # a half-made env of the app's own
    d.parent.mkdir(parents=True, exist_ok=True)
    d.symlink_to(Path(env).resolve(), target_is_directory=True)


def engine_cmds(eid: str, env: Path, uv: str = "uv") -> list[list[str]]:
    """uv commands that make a fresh runtime at the tested versions."""
    return [[uv, "venv", "--python", "3.12", "--allow-existing", str(env)],
            [uv, "pip", "install", "--python", str(Path(env) / "bin" / "python"), *ENGINES[eid]["install"]]]


def _installed(home: Path, mid: str) -> bool:
    d = model_dir(home, mid)
    return d.is_symlink() and d.exists() or (d / DONE).exists()


def status(home: Path, disk: Callable = shutil.disk_usage, mem: int | None = None, arm: bool | None = None,
           places: dict[str, list[Path]] | None = None, engines: dict[str, list[Path]] | None = None) -> dict:
    """Every pack with what is installed (downloaded, or used in place) and what was found on this Mac, plus what
    the Mac has: free disk, RAM and whether it is Apple Silicon."""
    found = find(home, places) if places else {}
    packs = []
    for p in PACKS:
        ms = []
        for m in p["models"]:
            d = model_dir(home, m["id"])
            ms.append({k: v for k, v in m.items() if k != "urls"} | {
                "installed": _installed(home, m["id"]), "in_place": str(d.resolve()) if d.is_symlink() else None,
                "found": found.get(m["id"])})
        eid = PACK_ENGINE[p["id"]]
        packs.append({**{k: v for k, v in p.items() if k != "models"}, "models": ms, "engine": eid,
                      "gb": round(sum(m["gb"] for m in p["models"]), 1),
                      "installed": all(m["installed"] for m in ms) and engine_ok(home, eid)})
    Path(home).mkdir(parents=True, exist_ok=True)
    if mem is None:
        import psutil
        mem = psutil.virtual_memory().total
    efound = find_engines(home, engines) if engines else {}
    eng = [{"id": eid, "name": e["name"], "version": e["version"], "installed": engine_ok(home, eid),
            "in_place": str(engine_dir(home, eid).resolve()) if engine_dir(home, eid).is_symlink() else None,
            "found": efound.get(eid)} for eid, e in ENGINES.items()]
    return {"packs": packs, "engines": eng, "free_gb": round(disk(str(home))[2] / 2**30), "ram_gb": round(mem / 2**30),
            "apple_silicon": platform.machine() == "arm64" if arm is None else arm,
            "ready": all(p["installed"] for p in packs if p["required"])}


Get = Callable[[str, dict], tuple[int, dict, Iterable[bytes]]]


def http_get(url: str, headers: dict) -> tuple[int, dict, Iterable[bytes]]:
    """GET with redirects; the body is streamed in 1 MB pieces."""
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), iter([])
    return r.status, dict(r.headers), iter(lambda: r.read(1 << 20), b"")


def _files(m: dict, get: Get, auth: dict) -> list[tuple[str, str, int | None]]:
    """(name, url, size) of every file of a model."""
    if m.get("urls"):
        return [(u.rsplit("/", 1)[1], u, None) for u in m["urls"]]
    code, _, body = get(f"https://huggingface.co/api/models/{m['repo']}/tree/main?recursive=1", auth)
    if code in (401, 403):
        raise NeedsLogin(f"ต้องเข้าสู่ระบบ: กดยอมรับเงื่อนไขที่ https://huggingface.co/{m['repo']} แล้วใส่ token ของคุณ")
    if code != 200:
        raise RuntimeError(f"รายชื่อไฟล์ของ {m['repo']} โหลดไม่ได้ ({code})")
    items = json.loads(b"".join(body))
    return [(f["path"], f"https://huggingface.co/{m['repo']}/resolve/main/{f['path']}", f.get("size"))
            for f in items if f.get("type") == "file"]


def download(m: dict, dest: Path, get: Get = http_get, token: str | None = None,
             progress: Callable[[int, int], None] = lambda done, total: None) -> None:
    """Fetch every file of model `m` into `dest`. A file already complete is skipped; a `.part` file is continued
    from where it stopped. `dest/.complete` is written last, so a stopped download is never taken as installed."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    files = _files(m, get, auth)
    total = sum(s or 0 for _, _, s in files)
    done = 0
    for name, url, size in files:
        out = dest / name
        if out.exists() and (size is None or out.stat().st_size == size):
            done += out.stat().st_size
            continue
        part = out.with_name(out.name + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        start = part.stat().st_size if part.exists() else 0
        code, _, body = get(url, {**auth, **({"Range": f"bytes={start}-"} if start else {})})
        if code in (401, 403):
            raise NeedsLogin(f"ต้องเข้าสู่ระบบ: กดยอมรับเงื่อนไขที่ https://huggingface.co/{m.get('repo', '')} แล้วใส่ token ของคุณ")
        if code not in (200, 206):
            raise RuntimeError(f"โหลด {name} ไม่สำเร็จ ({code})")
        if code == 200:
            start = 0  # the server sent the whole file
        done += start
        with open(part, "ab" if start else "wb") as f:
            for chunk in body:
                f.write(chunk)
                done += len(chunk)
                progress(done, total or done)
        os.replace(part, out)
    (dest / DONE).write_text(json.dumps({"id": m["id"], "source": m.get("repo") or m.get("urls")}))
    progress(done, total or done)


KEYCHAIN = ("Story Studio", "huggingface")


def save_token(token: str, run: Callable = subprocess.run) -> None:
    """The user's own Hugging Face token, kept in the login Keychain (updated if already there)."""
    if not token.replace("_", "").isalnum():
        raise ValueError("token ไม่ถูกต้อง")
    # through stdin (security -i), so the token never shows in the process list
    run(["security", "-i"], input=f'add-generic-password -U -s "{KEYCHAIN[0]}" -a "{KEYCHAIN[1]}" -w "{token}"\n',
        capture_output=True, text=True)


def load_token(run: Callable = subprocess.run) -> str | None:
    r = run(["security", "find-generic-password", "-s", KEYCHAIN[0], "-a", KEYCHAIN[1], "-w"], capture_output=True, text=True)
    return r.stdout.strip() or None if r.returncode == 0 else None


def _data_info(home: Path) -> dict:
    """Where the app keeps stories and characters, and the backup made when it took over the old folder."""
    f = Path(home) / "config.json"
    c = json.loads(f.read_text()) if f.exists() else {}
    return {"data_dir": c.get("data_dir"), "data_backup": c.get("data_backup")}


def routes(app, home: Path | None, get: Get = http_get, tokens: tuple[Callable, Callable] | None = None,
           places: dict[str, list[Path]] | None = None, run: Callable = subprocess.run, uv: str = "uv") -> None:
    """/api/setup for the installed app: status, licence-checked pack installs in a background thread, token."""
    import threading

    from fastapi import Body, HTTPException

    save, load = tokens or (save_token, load_token)
    state = {"installing": None, "model": None, "done": 0, "total": 0, "error": None, "need_login": False}
    lock = threading.Lock()

    @app.get("/api/setup")
    def setup_status():
        if not home:
            return {"packaged": False, "ready": True}
        pl = places if places is not None else {**default_places(), **engine_places()}
        return {"packaged": True, **status(home, places=pl, engines=pl), **state,
                "has_token": bool(load()), **_data_info(home)}

    @app.post("/api/setup/use")
    def setup_use(body: dict = Body(...)):
        """Use a model already on this Mac: the one found, or a folder the user chose."""
        if not home:
            raise HTTPException(400, "ใช้ได้เฉพาะแอปที่ติดตั้งจาก .dmg")
        mid = body.get("model", "")
        if mid not in DIRS and mid not in ENGINES:
            raise HTTPException(404, "ไม่รู้จักโมเดลนี้")
        pl = places if places is not None else {**default_places(), **engine_places()}
        if mid in ENGINES:
            path = body.get("path") or find_engines(home, {mid: pl.get(mid, [])}).get(mid)
            try:
                adopt_engine(home, mid, Path(path or "/nonexistent"))
            except ValueError as e:
                raise HTTPException(400, f"ใช้ตัวนี้ไม่ได้: {e}")
            return {"ok": True}
        path = body.get("path") or find(home, {mid: pl.get(mid, [])}).get(mid)
        if not path:
            raise HTTPException(400, "ไม่พบโมเดลนี้ในเครื่อง")
        try:
            adopt(home, mid, Path(path).expanduser())
        except ValueError as e:
            raise HTTPException(400, f"ใช้โฟลเดอร์นี้ไม่ได้: {e}")
        return {"ok": True}

    @app.post("/api/setup/token")
    def setup_token(body: dict = Body(...)):
        t = (body.get("token") or "").strip()
        if not t.startswith("hf_"):
            raise HTTPException(400, "token ของ Hugging Face ขึ้นต้นด้วย hf_")
        try:
            save(t)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/setup/install")
    def setup_install(body: dict = Body(...)):
        if not home:
            raise HTTPException(400, "ใช้ได้เฉพาะแอปที่ติดตั้งจาก .dmg")
        try:
            p = pack(body.get("pack", ""))
        except StopIteration:
            raise HTTPException(404, "ไม่รู้จักชุดนี้")
        if {m["id"] for m in p["models"]} - set(body.get("accept") or []):
            raise HTTPException(400, "อ่านและยอมรับเงื่อนไขการใช้ของทุกโมเดลในชุดนี้ก่อน")
        with lock:
            if state["installing"]:
                raise HTTPException(409, "กำลังติดตั้งชุดอื่นอยู่")
            state.update(installing=p["id"], error=None, need_login=False, done=0, total=0)

        def work():
            try:
                eid = PACK_ENGINE[p["id"]]
                if not engine_ok(home, eid):
                    state.update(model=eid, done=0, total=0)
                    for argv in engine_cmds(eid, engine_dir(home, eid), uv):
                        r = run(argv, capture_output=True, text=True)
                        if r.returncode:
                            raise RuntimeError(f"ติดตั้ง{ENGINES[eid]['name']}ไม่สำเร็จ: {(r.stderr or '').strip()[-300:]}")
                for m in p["models"]:
                    if _installed(home, m["id"]):
                        continue  # downloaded before, or used in place
                    state.update(model=m["id"], done=0, total=0)
                    download(m, model_dir(home, m["id"]), get=get, token=load() if m.get("gated") else None,
                             progress=lambda d, t: state.update(done=d, total=t))
            except NeedsLogin as e:
                state.update(error=str(e), need_login=True)
            except Exception as e:  # network, disk full: shown on the setup screen, the next try resumes
                state.update(error=f"ติดตั้งไม่สำเร็จ: {e}")
            finally:
                state.update(installing=None, model=None)

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}
