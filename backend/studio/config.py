"""config.json with first-run defaults: the models in ~/Downloads on the development Mac, or the app's own folder
(STUDIO_HOME, ~/Library/Application Support/Story Studio) when installed from the .dmg."""
import json
import os
from pathlib import Path

D = Path.home() / "Downloads"
APP = Path(__file__).resolve().parents[2]


def home() -> Path | None:
    """The installed app's own folder, set by the app launcher; None when run from the source checkout."""
    h = os.environ.get("STUDIO_HOME")
    return Path(h) if h else None


def packaged(h: Path) -> dict:
    """Defaults of the installed app: engines and models are put under `h` by the first-run setup."""
    e, m = h / "engines", h / "models"
    return {
        "ffmpeg": os.environ.get("STUDIO_FFMPEG") or "ffmpeg",  # the launcher points these at the copies inside the app
        "uv": os.environ.get("STUDIO_UV") or "uv",
        "zimage_bin": str(e / "image" / "bin" / "mflux-generate-z-image-turbo"),
        "flux2_bin": str(e / "image" / "bin" / "mflux-generate-flux2-edit"),
        "flux3_bin": str(e / "image" / "bin" / "mflux-generate-flux3-edit"),
        "ltx_bin": str(e / "video" / "bin" / "ltx-2-mlx"),
        "tts_python": str(e / "voice" / "bin" / "python"),
        "zimage_model": str(m / "z-image-turbo"),
        "flux2_model": str(m / "flux2-klein-4b"),
        "flux3_model": str(m / "flux3-klein"),
        "flux3_float16": True,
        "edit_engine": "flux3",  # TUM's choice (own use): best faces; FLUX.2 Klein 4B is the optional fast pack
        "ltx_model": str(m / "ltx-2.3"),
        "tts_model": str(m / "voxcpm2-8bit"),
        "higgs_model": "",
        "whisper_model": str(m / "whisper-large-v3-turbo"),
        "face_models": str(m / "face"),
        "data_dir": str(h / "data"),
    }


def defaults(home: Path | None = None) -> dict:
    mf = D / "ECHOES of LUMEN Asset (M1)" / "zimg-env" / "bin"
    return {
        "zimage_bin": str(mf / "mflux-generate-z-image-turbo"),
        "flux2_bin": str(mf / "mflux-generate-flux2-edit"),
        "ltx_bin": str(D / "MLX-VIDEO" / "ltx-2-mlx" / ".venv" / "bin" / "ltx-2-mlx"),
        "zimage_model": str(D / "Z-Image Turbo"),
        "flux2_model": str(D / "FLUX2-Klein-4B"),
        "flux3_bin": str(mf / "mflux-generate-flux3-edit"),
        "flux3_model": str(D / "models-bakeoff" / "flux3-klein-q8"),
        "flux3_float16": True,  # M1 GPUs lack bf16: 435s -> 324s per keyframe, image unchanged
        "edit_engine": "flux3",
        "translate": True,  # Thai shot text -> English via LM Studio before the image model
        "lms_bin": str(Path.home() / ".lmstudio" / "bin" / "lms"),
        "llm_url": "http://localhost:1234/v1",
        "translate_model": "huihui-qwen3.5-9b-abliterated",
        "ltx_model": str(D / "MLX-VIDEO" / "ltx-2.3-mlx-q4"),
        "tts_python": str(D / "StoryStudio-TTS" / ".venv" / "bin" / "python"),
        "tts_model": str(D / "models-tts" / "VoxCPM2-8bit"),
        # optional, never bundled: research/non-commercial licence with a creator grant (credit required)
        "higgs_model": str(D / "models-tts" / "higgs-tts-3-4b"),
        "whisper_model": str(D / "models-tts" / "whisper-large-v3-turbo"),
        "face_models": str(D / "models-face"),  # YuNet + SFace (OpenCV Zoo), scores realistic faces
        "data_dir": str(APP / "studio_data"),
        "port": 8790,
    } | (packaged(Path(home)) if home else {})


def load(path: Path, home: Path | None = None) -> dict:
    path = Path(path)
    cfg = defaults(home)
    if path.exists():
        cfg.update(json.loads(path.read_text()))
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    # config.example.json uses ~ so it fits any Mac
    return {k: str(Path(v).expanduser()) if isinstance(v, str) and v.startswith("~") else v for k, v in cfg.items()}


OLD_DATA = [Path.home() / "Downloads" / "StoryStudio-App" / "studio_data"]  # where start.command keeps its stories


def adopt_old_data(home: Path, places: list[Path] = OLD_DATA, now: str | None = None) -> dict:
    """The installed app's first start: if stories made with start.command are on this Mac, use that folder in
    place (after one backup copy beside it), so the stories and characters carry over. A data folder already set
    in the app's config.json is never changed."""
    import shutil
    import time
    f = Path(home) / "config.json"
    saved = json.loads(f.read_text()) if f.exists() else {}
    if saved.get("data_dir"):
        return saved
    old = next((Path(p) for p in places if (Path(p) / "projects").is_dir() or (Path(p) / "characters").is_dir()), None)
    if not old:
        return saved
    backup = old.parent / f"{old.name}-backup-{now or time.strftime('%Y%m%d-%H%M')}"
    shutil.copytree(old, backup, ignore=shutil.ignore_patterns(".studio.lock"))
    saved |= {"data_dir": str(old), "data_backup": str(backup)}
    f.write_text(json.dumps(saved, indent=2, ensure_ascii=False))
    return saved
