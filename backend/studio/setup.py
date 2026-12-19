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
     "about": "สร้างตัวละครและวาดภาพทุกช็อต ใช้ได้ทันทีไม่ต้องมีบัญชี Hugging Face",
     "models": [
         {"id": "zimage", "name": "Z-Image Turbo", "use": "ภาพต้นแบบตัวละคร", "repo": "Tongyi-MAI/Z-Image-Turbo",
          "gb": 5.5, "convert": "q4", "licence": APACHE[0], "licence_url": APACHE[1]},
         {"id": "flux2", "name": "FLUX.2 Klein 4B", "use": "วาดช็อตจากภาพต้นแบบ", "repo": "black-forest-labs/FLUX.2-klein-4B",
          "gb": 4.3, "convert": "q4", "licence": APACHE[0], "licence_url": APACHE[1]},
         {"id": "face", "name": "YuNet + SFace (OpenCV Zoo)", "use": "ให้คะแนนความเหมือนของหน้า", "gb": 0.04,
          "urls": ["https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                   "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"],
          "licence": "MIT (YuNet) · Apache-2.0 (SFace)", "licence_url": "https://github.com/opencv/opencv_zoo"},
     ]},
    {"id": "flux3", "name": "คุณภาพสูงสุด (FLUX 3)", "required": False,
     "about": "หน้าเหมือนตัวละครมากที่สุด ต้องกดยอมรับเงื่อนไขบน Hugging Face และใช้ token ของคุณเอง",
     "models": [
         {"id": "flux3", "name": "FLUX 3 Image Klein", "use": "วาดช็อตคุณภาพสูง", "repo": "black-forest-labs/flux-3-image-klein",
          "gb": 9.2, "convert": "q8", "gated": True, "licence": "FLUX Kommunity License",
          "licence_url": "https://huggingface.co/black-forest-labs/flux-3-image-klein",
          "terms": "ใช้เชิงพาณิชย์ได้ฟรีเมื่อรายได้ไม่เกิน 5 ล้านดอลลาร์ต่อปี ต้องตรวจเนื้อหาที่สร้าง และบอกผู้ชมว่าสร้างด้วย AI"}]},
    {"id": "video", "name": "วิดีโอ", "required": False,
     "about": "ทำให้แต่ละช็อตเคลื่อนไหว ใช้ RAM สูงสุดราว 16 GB",
     "models": [
         {"id": "ltx", "name": "LTX-2.3 (MLX q4)", "use": "ภาพนิ่ง → วิดีโอ", "repo": "dgrauet/ltx-2.3-mlx-q4", "verify": True,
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


def status(home: Path, disk: Callable = shutil.disk_usage, mem: int | None = None, arm: bool | None = None) -> dict:
    """Every pack with what is installed, plus what the Mac has: free disk, RAM and whether it is Apple Silicon."""
    packs = []
    for p in PACKS:
        ms = [{k: v for k, v in m.items() if k not in ("urls",)} | {"installed": (model_dir(home, m["id"]) / DONE).exists()}
              for m in p["models"]]
        packs.append({**{k: v for k, v in p.items() if k != "models"}, "models": ms,
                      "gb": round(sum(m["gb"] for m in p["models"]), 1), "installed": all(m["installed"] for m in ms)})
    Path(home).mkdir(parents=True, exist_ok=True)
    if mem is None:
        import psutil
        mem = psutil.virtual_memory().total
    return {"packs": packs, "free_gb": round(disk(str(home))[2] / 2**30), "ram_gb": round(mem / 2**30),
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


def routes(app, home: Path | None, get: Get = http_get, tokens: tuple[Callable, Callable] | None = None) -> None:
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
        return {"packaged": True, **status(home), **state, "has_token": bool(load())}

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
                for m in p["models"]:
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
