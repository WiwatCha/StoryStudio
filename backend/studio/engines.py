"""Build argv for the MLX command-line engines (flags checked against --help, Dec 2026)."""
import sys

from . import exporter, planner, voice
from .validate import check_frames, check_size

ENGINES = ("zimage", "flux2", "flux3", "ltx", "extend", "plan", "export", "tts")
EDIT_ENGINES = {"flux3": "แม่นยำ (FLUX 3)", "flux2": "เร็ว (FLUX.2)"}


def build(job: dict, cfg: dict) -> list[str]:
    e = job["engine"]
    if e == "plan":  # LM Studio, run as a script so it takes its turn in the queue
        return [sys.executable, planner.__file__, job["input"], job["output"]]
    if e == "export":
        return [sys.executable, exporter.__file__, job["input"]]
    if e == "tts":  # VoxCPM2 in its own venv (mlx-audio); the worker reads the line from the input file
        return [cfg["tts_python"], voice.__file__, job["input"]]
    w, h = int(job["width"]), int(job["height"])
    check_size(w, h)
    seed, prompt, out = str(job["seed"]), job["prompt"], job["output"]
    if e == "zimage":
        return [cfg["zimage_bin"], "--model", cfg["zimage_model"], "--width", str(w), "--height", str(h),
                "--steps", "9", "--seed", seed, "--prompt", prompt, "--output", out]
    if e in EDIT_ENGINES:
        refs = list(job.get("refs") or [])
        if not refs:
            raise ValueError("ต้องมีภาพอ้างอิงอย่างน้อย 1 ภาพ")
        extra = ["--compute-precision", "float16"] if e == "flux3" and cfg.get("flux3_float16") else []
        return [cfg[f"{e}_bin"], "--model", cfg[f"{e}_model"], *extra, "--image-paths", *refs,
                "--width", str(w), "--height", str(h), "--seed", seed, "--prompt", prompt, "--output", out]
    if e == "ltx":
        n = int(job["frames"])
        check_frames(n)
        return [cfg["ltx_bin"], "generate", "--distilled", "--model", cfg["ltx_model"], "-f", str(n),
                "--frame-rate", "24", "-W", str(w), "-H", str(h), "--seed", seed,
                "--image", job["image"], "0", "1.0",
                *(["--image", job["end_image"], str(n - 1), "1.0"] if job.get("end_image") else []),
                "--low-ram", "--prompt", prompt, "-o", out]
    if e == "extend":  # continue a take: only the new window (last 25 frames + 8 per latent) is generated
        return [cfg["ltx_bin"], "extend", "--distilled", "--model", cfg["ltx_model"], "--video", job["video"],
                "--extend-frames", str(job.get("extend_frames", 6)), "--direction", "after", "--low-ram",
                "--seed", seed, "--prompt", prompt, "-o", out]
    raise ValueError(f"ไม่รู้จักเครื่องมือ {e}")
