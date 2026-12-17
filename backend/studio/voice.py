"""Voice-over worker: run with the TTS venv's python (mlx-audio + VoxCPM2), one line per process.

usage: python voice.py IN.json   where IN.json = {"model", "text", "output", "seed", "instruct" | "ref_audio"}
Only the stdlib is imported at module level, so the app can import request() and wav_seconds() too.
"""
import json
import sys
import time
import wave


def request(job: dict) -> dict:
    """Keyword arguments for VoxCPM2: a clone uses the reference clip alone (tested better than adding a
    description); otherwise the description designs the voice."""
    out = {"text": job["text"], "seed": int(job.get("seed") or 0)}
    if job.get("ref_audio"):
        out["ref_audio"] = job["ref_audio"]
    elif job.get("instruct"):
        out["instruct"] = job["instruct"]
    return {k: out[k] for k in ("text", "instruct", "ref_audio", "seed") if k in out}


def wav_seconds(path: str) -> float:
    try:
        with wave.open(path, "rb") as w:
            return round(w.getnframes() / float(w.getframerate()), 2)
    except (OSError, wave.Error, EOFError, ZeroDivisionError):
        return 0.0


def main(argv: list[str]) -> int:
    job = json.load(open(argv[1], encoding="utf-8"))
    kw = request(job)
    seed = kw.pop("seed")
    import mlx.core as mx
    import numpy as np
    from mlx_audio.tts.utils import load

    t = time.time()
    model = load(job["model"])
    print(f"โหลดโมเดลเสียง {time.time() - t:.1f} วิ", flush=True)
    mx.random.seed(seed)
    parts, sr = [], 48000
    for r in model.generate(**kw):
        parts.append(np.array(r.audio, dtype=np.float32).reshape(-1))
        sr = r.sample_rate
    audio = np.concatenate(parts) if parts else np.zeros(0, np.float32)
    if audio.size < sr // 4 or float(np.sqrt(np.mean(audio ** 2))) < 0.003:
        print("โมเดลไม่ได้สร้างเสียงออกมา ลองสุ่มใหม่อีกครั้ง", flush=True)
        return 1
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")  # 16-bit PCM: plays everywhere, readable by wave
    with wave.open(job["output"], "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())
    print(f"เสียงยาว {len(audio) / sr:.1f} วิ · Peak MLX memory: {mx.get_peak_memory() / 1e9:.2f} GB", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
