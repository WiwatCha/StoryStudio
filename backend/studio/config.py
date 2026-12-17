"""config.json with first-run defaults pointing at the models in ~/Downloads."""
import json
from pathlib import Path

D = Path.home() / "Downloads"
APP = Path(__file__).resolve().parents[2]


def defaults() -> dict:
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
    }


def load(path: Path) -> dict:
    path = Path(path)
    cfg = defaults()
    if path.exists():
        cfg.update(json.loads(path.read_text()))
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    # config.example.json uses ~ so it fits any Mac
    return {k: str(Path(v).expanduser()) if isinstance(v, str) and v.startswith("~") else v for k, v in cfg.items()}
