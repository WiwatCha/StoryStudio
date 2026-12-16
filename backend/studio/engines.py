"""Build argv for the MLX command-line engines (flags checked against --help, Dec 2026)."""
from .validate import check_frames, check_size

ENGINES = ("zimage", "flux2", "ltx")


def build(job: dict, cfg: dict) -> list[str]:
    e = job["engine"]
    w, h = int(job["width"]), int(job["height"])
    check_size(w, h)
    seed, prompt, out = str(job["seed"]), job["prompt"], job["output"]
    if e == "zimage":
        return [cfg["zimage_bin"], "--model", cfg["zimage_model"], "--width", str(w), "--height", str(h),
                "--steps", "9", "--seed", seed, "--prompt", prompt, "--output", out]
    if e == "flux2":
        refs = list(job.get("refs") or [])
        if not refs:
            raise ValueError("ต้องมีภาพอ้างอิงอย่างน้อย 1 ภาพ")
        return [cfg["flux2_bin"], "--model", cfg["flux2_model"], "--image-paths", *refs,
                "--width", str(w), "--height", str(h), "--seed", seed, "--prompt", prompt, "--output", out]
    if e == "ltx":
        n = int(job["frames"])
        check_frames(n)
        return [cfg["ltx_bin"], "generate", "--distilled", "--model", cfg["ltx_model"], "-f", str(n),
                "--frame-rate", "24", "-W", str(w), "-H", str(h), "--seed", seed,
                "--image", job["image"], "0", "1.0", "--low-ram", "--prompt", prompt, "-o", out]
    raise ValueError(f"ไม่รู้จักเครื่องมือ {e}")
