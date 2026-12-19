import json
import re
import shutil
import subprocess

import pytest

from studio import exporter


def test_srt_format_and_thai():
    text = exporter.srt([(0, 2.5, "สวัสดี: “ครับ”"), (2.5, 3.0, ""), (3.0, 64.25, "บรรทัด\nสอง")])
    assert text == ("1\n00:00:00,000 --> 00:00:02,500\nสวัสดี: “ครับ”\n\n"
                    "2\n00:00:03,000 --> 00:01:04,250\nบรรทัด\nสอง\n")


def test_timeline_with_crossfade():
    assert exporter.timeline([4, 3, 5], 0.5) == [(0, 4), (3.5, 6.5), (6.0, 11.0)]
    assert exporter.timeline([2, 2], 0) == [(0, 2), (2, 4)]


def test_parse_probe():
    err = "Duration: 00:00:04.04, start: 0.000000\n Stream #0:1[0x2](und): Audio: aac"
    assert exporter.probe_text(err) == (4.04, True)
    assert exporter.probe_text("Duration: 00:01:02.50, start\n Stream #0:0: Video: h264") == (62.5, False)


def spec(tmp_path, **kw):
    s = {"clips": [{"shot": 1, "path": "a.mp4", "start": 0, "end": None, "duration": 2.0, "audio": True},
                   {"shot": 2, "path": "b.mp4", "start": 0.5, "end": 1.5, "duration": 2.0, "audio": False}],
         "xfade": 0.25, "subs": ["สวัสดี", ""], "burn": True, "music": None, "music_vol": 0.3, "keep_audio": True,
         "strip": True, "width": 512, "height": 320, "output": str(tmp_path / "out.mp4"),
         "srt": str(tmp_path / "out.srt"), "stills": [], "needles": []}
    s.update(kw)
    return s


def test_command_strips_metadata(tmp_path):
    cmd = exporter.command(spec(tmp_path))
    j = " ".join(cmd)
    for flag in ("-map_metadata -1", "-map_chapters -1", "-fflags +bitexact", "-flags:v +bitexact",
                 "-flags:a +bitexact", "filter_units=remove_types=6"):
        assert flag in j
    assert "xfade=transition=fade:duration=0.25:offset=1.75" in j
    assert "subtitles=" in j and "anullsrc" in j  # clip 2 has no audio track
    keep = " ".join(exporter.command(spec(tmp_path, strip=False)))
    assert "-map_metadata -1" not in keep


def make_clip(path, color, audio=True):
    a = ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"] if audio else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=512x320:r=24:d=2", *a,
                    "-metadata", "comment=PROMPT a secret prompt text", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    *(["-c:a", "aac"] if audio else []), "-shortest", str(path)], check=True)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_render_with_music_subtitles_and_no_metadata(tmp_path):
    make_clip(tmp_path / "a.mp4", "red")
    make_clip(tmp_path / "b.mp4", "blue", audio=False)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=1",
                    "-metadata", "title=Song by someone", str(tmp_path / "m.mp3")], check=True)
    (tmp_path / "k.png").write_bytes((tmp_path / "a.mp4").read_bytes()[:0] or b"")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=64x64:d=1", "-frames:v", "1",
                    "-metadata", "comment=PROMPT still", str(tmp_path / "k.png")], check=True)
    s = spec(tmp_path, clips=[{"shot": 1, "path": str(tmp_path / "a.mp4"), "start": 0, "end": None},
                              {"shot": 2, "path": str(tmp_path / "b.mp4"), "start": 0.5, "end": 1.5}],
             music=str(tmp_path / "m.mp3"), stills=[{"src": str(tmp_path / "k.png"), "dst": str(tmp_path / "s" / "1.png")}],
             needles=["secret prompt", "Song by", "PROMPT"])
    (tmp_path / "spec.json").write_text(json.dumps(s, ensure_ascii=False))
    r = subprocess.run(["python", exporter.__file__, str(tmp_path / "spec.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    info = subprocess.run(["ffmpeg", "-i", str(tmp_path / "out.mp4")], capture_output=True, text=True).stderr
    dur, has_audio = exporter.probe_text(info)
    assert abs(dur - 2.75) < 0.15 and has_audio
    assert "Metadata" not in info.split("Duration")[0].split("out.mp4")[-1] or "encoder" not in info
    assert exporter.leaks(str(tmp_path / "out.mp4"), s["needles"] + ["Lavf", "x264 -"]) == []
    assert exporter.leaks(str(tmp_path / "s" / "1.png"), ["PROMPT", "Lavc"]) == []
    assert "สวัสดี" in (tmp_path / "out.srt").read_text()
    assert re.search(r"00:00:00,000 --> 00:00:02,000", (tmp_path / "out.srt").read_text())


def test_start_past_clip_is_clamped():
    s = {"clips": [{"start": 5, "end": None, "duration": 2.0}, {"start": 0.5, "end": 0.2, "duration": 2.0}]}
    exporter.clamp(s)
    assert s["clips"][0]["start"] < 2.0 and exporter._lengths(s)[0] > 0
    assert exporter._lengths(s)[1] > 0


def test_clean_png_drops_text_chunks(tmp_path):
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
           + chunk(b"tEXt", b"prompt\x00secret prompt /Users/me") + chunk(b"iTXt", b"x\x00\x00\x00\x00\x00y")
           + chunk(b"IDAT", zlib.compress(b"\x00\x00")) + chunk(b"IEND", b""))
    (tmp_path / "a.png").write_bytes(png)
    exporter.clean_png(str(tmp_path / "a.png"), str(tmp_path / "b.png"))
    out = (tmp_path / "b.png").read_bytes()
    assert b"secret" not in out and b"tEXt" not in out and b"iTXt" not in out
    assert out.startswith(b"\x89PNG") and b"IDAT" in out and out.endswith(chunk(b"IEND", b""))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_render_with_voice_ducks_music(tmp_path):
    """Silent clips + quiet music + a loud voice at 1.0 s: the voice is there, music dips while it speaks."""
    make_clip(tmp_path / "a.mp4", "red", audio=False)
    make_clip(tmp_path / "b.mp4", "blue", audio=False)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=8",
                    str(tmp_path / "m.mp3")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=1000:duration=1",
                    "-metadata", "comment=PROMPT voice", str(tmp_path / "v.wav")], check=True)
    s = spec(tmp_path, clips=[{"shot": 1, "path": str(tmp_path / "a.mp4"), "start": 0, "end": None},
                              {"shot": 2, "path": str(tmp_path / "b.mp4"), "start": 0, "end": None}],
             music=str(tmp_path / "m.mp3"), stills=[], needles=["PROMPT"], subs=[], xfade=0)
    s["music_vol"] = 1.0
    s["voices"] = [{"path": str(tmp_path / "v.wav"), "clip": 0, "offset": 1.0}]
    (tmp_path / "spec.json").write_text(json.dumps(s, ensure_ascii=False))
    r = subprocess.run(["python", exporter.__file__, str(tmp_path / "spec.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "out.mp4"), "-f", "s16le", "-ac", "1",
                          "-ar", "8000", "-"], capture_output=True).stdout
    import array
    import cmath
    a = array.array("h", raw)

    def tone(freq, t0, t1):  # strength of one frequency in a window (single DFT bin)
        seg = a[int(t0 * 8000):int(t1 * 8000)]
        return abs(sum(x * cmath.exp(-2j * cmath.pi * freq * n / 8000) for n, x in enumerate(seg))) / len(seg)
    assert tone(1000, 1.2, 1.8) > 500  # the voice is there
    music_alone, music_under_voice, music_after = tone(220, 0.2, 0.8), tone(220, 1.2, 1.8), tone(220, 2.6, 3.2)
    assert music_under_voice < music_alone * 0.6  # music dips under the voice
    assert music_after > music_alone * 0.7  # and comes back once the voice ends
    assert exporter.leaks(str(tmp_path / "out.mp4"), ["PROMPT", "Lavf"]) == []


def test_ai_label_is_burned_in_a_corner(tmp_path):
    j = " ".join(exporter.command(spec(tmp_path, ai_label="สร้างด้วย AI", label_ass=str(tmp_path / "label.ass"))))
    assert j.count("subtitles=") == 2 and "label.ass" in j  # the subtitles, then the label on top
    assert "label.ass" not in " ".join(exporter.command(spec(tmp_path)))
    style = next(l for l in exporter.label_ass("สร้างด้วย AI", 512, 320).splitlines() if l.startswith("Style:")).split(",")
    assert style[10] == "9" and "สร้างด้วย AI" in exporter.label_ass("สร้างด้วย AI", 512, 320)


def test_ffmpeg_comes_from_the_spec(tmp_path):
    assert exporter.command(spec(tmp_path, ffmpeg="/app/bin/ffmpeg"))[0] == "/app/bin/ffmpeg"
    assert exporter.command(spec(tmp_path))[0] == "ffmpeg"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_render_with_ai_label_and_disclosure_note(tmp_path):
    make_clip(tmp_path / "a.mp4", "red")
    s = spec(tmp_path, clips=[{"shot": 1, "path": str(tmp_path / "a.mp4"), "start": 0, "end": None}], subs=[""],
             ai_label="สร้างด้วย AI", label_ass=str(tmp_path / "label.ass"),
             disclosure="วิดีโอนี้สร้างด้วย AI", disclosure_file=str(tmp_path / "ai.txt"))
    (tmp_path / "spec.json").write_text(json.dumps(s, ensure_ascii=False))
    r = subprocess.run(["python", exporter.__file__, str(tmp_path / "spec.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "ai.txt").read_text(encoding="utf-8").startswith("วิดีโอนี้สร้างด้วย AI")
