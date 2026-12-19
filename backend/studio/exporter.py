"""Join the chosen takes into one MP4 with ffmpeg: trims, crossfades, Thai subtitles, music.

Runs as a queue job (`python exporter.py SPEC.json`). With "strip" on (the default in the app) the file carries no
metadata: no title/comment/encoder tags, no chapters, bit-exact muxing and the x264 settings SEI removed; stills are
re-encoded without their text chunks. The prompts and seeds stay in the project's provenance file, not in the export.
Standard library only, so the queue can run this file directly.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FONT = "Thonburi"  # macOS Thai font that libass finds


def ts(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(entries: list[tuple[float, float, str]]) -> str:
    """entries: (start, end, text); empty texts are skipped but keep their number out of the file."""
    blocks, n = [], 0
    for start, end, text in entries:
        if not text.strip():
            continue
        n += 1
        blocks.append(f"{n}\n{ts(start)} --> {ts(end)}\n{text.strip()}\n")
    return "\n".join(blocks)


def timeline(durs: list[float], xfade: float) -> list[tuple[float, float]]:
    """Where each clip sits in the finished video when neighbours overlap by xfade seconds."""
    out, t = [], 0.0
    for d in durs:
        out.append((round(t, 3), round(t + d, 3)))
        t += d - xfade
    return out


def probe_text(stderr: str) -> tuple[float, bool]:
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", stderr)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    return dur, bool(re.search(r"Stream #\S+.*Audio:", stderr))


def probe(path: str, ffmpeg: str = "ffmpeg") -> tuple[float, bool]:
    return probe_text(subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True).stderr)


def label_ass(text: str, w: int, h: int) -> str:
    """An ASS file that shows `text` small and half-transparent in the top-right corner for the whole video."""
    size = max(10, round(h / 26))
    return ("[Script Info]\nScriptType: v4.00+\n"
            f"PlayResX: {w}\nPlayResY: {h}\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV\n"
            f"Style: L,{FONT},{size},&H40FFFFFF,&H80000000,&H00000000,0,1,1,0,9,10,10,8\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Text\n"
            f"Dialogue: 0,0:00:00.00,9:59:59.00,L,{text}\n")


def _esc(path: str) -> str:
    """A file path inside a filtergraph option."""
    return "".join("\\" + ch if ch in "\\':,[];" else ch for ch in path)


def _lengths(spec: dict) -> list[float]:
    return [(c["end"] if c.get("end") else c["duration"]) - (c.get("start") or 0) for c in spec["clips"]]


def clamp(spec: dict) -> None:
    """Trims that fall outside a clip (e.g. set on a longer take) shrink to fit; at least 0.2 s stays."""
    for c in spec["clips"]:
        d = c["duration"]
        c["start"] = min(max(c.get("start") or 0, 0), max(d - 0.2, 0))
        if c.get("end") is not None and not (c["start"] + 0.2 <= c["end"] <= d):
            c["end"] = None


def strip_flags() -> list[str]:
    return ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
            "-flags:a", "+bitexact", "-bsf:v", "filter_units=remove_types=6",  # x264 settings SEI
            "-metadata:s:v", "encoder=", "-metadata:s:a", "encoder="]  # "Lavc libx264" encoder names


def command(spec: dict) -> list[str]:
    clips, x = spec["clips"], float(spec.get("xfade") or 0)
    w, h = int(spec["width"]), int(spec["height"])
    lens = _lengths(spec)
    x = min(x, *(d / 2 for d in lens)) if len(clips) > 1 else 0.0
    total = sum(lens) - x * (len(clips) - 1)
    args = [spec.get("ffmpeg") or "ffmpeg", "-y", "-hide_banner", "-v", "error", "-stats"]
    for c in clips:
        args += ["-i", c["path"]]
    if spec.get("music"):
        args += ["-stream_loop", "-1", "-i", spec["music"]]
    voices = [v for v in spec.get("voices") or [] if 0 <= int(v["clip"]) < len(clips)]
    first_voice = len(clips) + (1 if spec.get("music") else 0)
    for v in voices:
        args += ["-i", v["path"]]
    f = []
    for i, c in enumerate(clips):
        s = c.get("start") or 0
        e = s + lens[i]
        f.append(f"[{i}:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,fps=24,"
                 f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                 f"format=yuv420p[v{i}]")
        if spec.get("keep_audio", True) and c.get("audio"):
            f.append(f"[{i}:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS,"
                     f"aformat=sample_rates=48000:channel_layouts=stereo[a{i}]")
        else:
            f.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={lens[i]}[a{i}]")
    if len(clips) == 1:
        f.append("[v0]null[vj]")
        f.append("[a0]anull[aj]")
    elif x > 0:
        v, a, off = "v0", "a0", 0.0
        for i in range(1, len(clips)):
            off += lens[i - 1] - x
            f.append(f"[{v}][v{i}]xfade=transition=fade:duration={x}:offset={round(off, 3)}[x{i}]")
            f.append(f"[{a}][a{i}]acrossfade=d={x}[y{i}]")
            v, a = f"x{i}", f"y{i}"
        f.append(f"[{v}]null[vj]")
        f.append(f"[{a}]anull[aj]")
    else:
        f.append("".join(f"[v{i}][a{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[vj][aj]")
    if spec.get("burn") and any((t or "").strip() for t in spec.get("subs") or []):
        size = max(14, round(18 * 288 / 320))  # libass scales from a 288-line canvas
        f.append(f"[vj]subtitles=filename={_esc(spec.get('srt_filter') or spec['srt'])}:force_style='FontName={FONT},FontSize={size},"
                 f"Outline=1.6,Shadow=0,MarginV=22'[vs]")
    else:
        f.append("[vj]null[vs]")
    if spec.get("ai_label"):  # a small "made with AI" mark in the top-right corner, the whole video long
        f.append(f"[vs]subtitles=filename={_esc(spec['label_ass'])}[vf]")
    else:
        f.append("[vs]null[vf]")
    if voices:  # each line placed where its shot starts on the final timeline, plus its offset
        starts = [a for a, _ in timeline(lens, x)]
        for k, v in enumerate(voices):
            i = int(v["clip"])
            # the offset counts from the start of the untrimmed clip (as previewed on the voice page)
            into = float(v.get("offset") or 0) - float(clips[i].get("start") or 0)
            head = f"atrim=start={round(-into, 3)},asetpts=PTS-STARTPTS," if into < 0 else ""
            ms = round((starts[i] + max(into, 0)) * 1000)
            f.append(f"[{first_voice + k}:a]{head}aformat=sample_rates=48000:channel_layouts=stereo,"
                     f"adelay={ms}|{ms}[vo{k}]")
        if len(voices) > 1:
            f.append("".join(f"[vo{k}]" for k in range(len(voices)))
                     + f"amix=inputs={len(voices)}:duration=longest:normalize=0[vo]")
        else:
            f.append("[vo0]anull[vo]")
    if spec.get("music"):
        m = len(clips)
        vol = float(spec.get("music_vol", 0.25))
        fade = max(total - 1.5, 0)
        f.append(f"[{m}:a]atrim=0:{round(total, 3)},asetpts=PTS-STARTPTS,aformat=sample_rates=48000:"
                 f"channel_layouts=stereo,volume={vol},afade=t=out:st={round(fade, 3)}:d=1.5[mu]")
        if voices:  # music dips under the voice (sidechain), then comes back
            f.append("[vo]asplit=2[vmix][vk0]")
            f.append("[vk0]apad[vkey]")  # the key must outlast the music, or the music stops when the last line ends
            f.append("[mu][vkey]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=500[md]")
            f.append("[aj][md][vmix]amix=inputs=3:duration=first:normalize=0[af]")
        else:
            f.append("[aj][mu]amix=inputs=2:duration=first:normalize=0[af]")
    elif voices:
        f.append("[aj][vo]amix=inputs=2:duration=first:normalize=0[af]")
    else:
        f.append("[aj]anull[af]")
    args += ["-filter_complex", ";".join(f), "-map", "[vf]", "-map", "[af]", "-t", str(round(total, 3)),
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if spec.get("strip", True):
        args += strip_flags()
    return args + [spec["output"]]


PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"pHYs"}


def clean_png(src: str, dst: str) -> None:
    """Copy a PNG keeping only picture chunks: the image models write their prompt and paths in text chunks,
    which ffmpeg carries over, so they are dropped here byte for byte (pixels untouched)."""
    data = Path(src).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"ไม่ใช่ไฟล์ PNG: {Path(src).name}")
    out, i = [data[:8]], 8
    while i + 8 <= len(data):
        n = int.from_bytes(data[i:i + 4], "big")
        kind = data[i + 4:i + 8]
        if kind in PNG_KEEP:
            out.append(data[i:i + 12 + n])
        i += 12 + n
        if kind == b"IEND":
            break
    Path(dst).write_bytes(b"".join(out))


def leaks(path: str, needles: list[str]) -> list[str]:
    """Long needles anywhere; short ones (Lavf...) only where tags live: the header (moov is at the front with
    +faststart) and the tail, so random bytes in the picture data cannot match by chance."""
    data = Path(path).read_bytes()
    ends = data[:262_144] + data[-65_536:]
    return [n for n in needles if n and n.encode("utf-8") in (data if len(n) >= 8 else ends)]


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    for c in spec["clips"]:
        if not Path(c["path"]).exists():
            print(f"ช็อต {c['shot']}: ไม่พบไฟล์วิดีโอที่เลือกไว้ ({Path(c['path']).name})", flush=True)
            return 1
        c["duration"], c["audio"] = probe(c["path"], spec.get("ffmpeg") or "ffmpeg")
    clamp(spec)
    if spec.get("music") and not Path(spec["music"]).exists():
        print("ไม่พบไฟล์เพลง", flush=True)
        return 1
    out = Path(spec["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    lens = _lengths(spec)
    x = min(float(spec.get("xfade") or 0), *(d / 2 for d in lens)) if len(lens) > 1 else 0.0
    places = timeline(lens, x)
    subs = spec.get("subs") or []
    if any((t or "").strip() for t in subs):
        Path(spec["srt"]).write_text(srt([(a, b, subs[i] if i < len(subs) else "") for i, (a, b) in
                                          enumerate(places)]), encoding="utf-8")
        safe = Path(tempfile.mkdtemp()) / "subs.srt"  # a plain path for the filtergraph (no quotes or colons)
        shutil.copy(spec["srt"], safe)
        spec["srt_filter"] = str(safe)
    if spec.get("ai_label"):
        Path(spec["label_ass"]).write_text(label_ass(spec["ai_label"], int(spec["width"]), int(spec["height"])), encoding="utf-8")
    print(f"ตัดต่อ {len(spec['clips'])} ช็อต ยาว {sum(lens) - x * (len(lens) - 1):.1f} วินาที", flush=True)
    r = subprocess.run(command(spec))
    if r.returncode != 0 or not out.exists():
        print("ffmpeg ทำวิดีโอไม่สำเร็จ", flush=True)
        return 1
    if spec.get("credits"):  # Higgs creator grant: the credit goes in the video's description, shown prominently
        Path(spec["credits_file"]).write_text(
            "ใส่ข้อความนี้ในคำอธิบายคลิปให้เห็นชัด (ไม่ใช่ซ่อนท้ายเครดิต)\n"
            "Put this in the video description, clearly visible:\n\n" + spec["credits"] + "\n", encoding="utf-8")
    if spec.get("disclosure"):
        Path(spec["disclosure_file"]).write_text(spec["disclosure"] + "\n", encoding="utf-8")
    strip = spec.get("strip", True)
    for s in spec.get("stills") or []:
        Path(s["dst"]).parent.mkdir(parents=True, exist_ok=True)
        if strip and s["src"].lower().endswith(".png"):
            clean_png(s["src"], s["dst"])
        elif strip:
            subprocess.run([spec.get("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-i", s["src"], "-map_metadata", "-1",
                            "-fflags", "+bitexact", "-flags", "+bitexact", s["dst"]], check=True)
        else:
            shutil.copy(s["src"], s["dst"])
    if strip:
        needles = list(spec.get("needles") or []) + ["Lavf", "Lavc", "x264 - core"]
        bad = leaks(str(out), needles) + [n for s in spec.get("stills") or [] for n in leaks(s["dst"], needles)]
        if bad:
            out.unlink(missing_ok=True)
            print("ยังพบข้อมูลในไฟล์ จึงไม่บันทึกไฟล์นี้: " + ", ".join(sorted(set(bad))), flush=True)
            return 1
        print("ตรวจแล้ว ไม่มี metadata ในไฟล์", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
