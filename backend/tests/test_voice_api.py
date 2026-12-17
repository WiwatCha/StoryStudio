"""Voice-over step: character and narrator voices, lines per shot, takes, export mix. Model runs are faked."""
import json
import struct
import sys
import wave

import pytest
from fastapi.testclient import TestClient

from studio import engines, exporter, voice
from studio.app import create_app
from test_api import FAKE, FakeTranslator, idle
from test_phase2_api import argv as p2argv, shots_with_keyframes

WAV_WRITER = ("import sys,wave; w=wave.open(sys.argv[1],'wb'); w.setnchannels(1); w.setsampwidth(2); "
              "w.setframerate(16000); w.writeframes(b'\\x00\\x00'*int(16000*float(sys.argv[2]))); w.close()")


def argv(job):
    if job["engine"] == "tts":
        return [sys.executable, "-c", WAV_WRITER, job["output"], "1.5"]
    return p2argv(job)


@pytest.fixture
def c(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=argv, translator=FakeTranslator())
    with TestClient(app) as cl:
        cl.app_ref = app
        yield cl


def with_takes(c):
    pid, p, _ = shots_with_keyframes(c)
    for s in p["shots"]:
        c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    return pid, c.get(f"/api/projects/{pid}").json()


def test_tts_argv_uses_tts_python_and_worker():
    cfg = {"tts_python": "/v/bin/python", "tts_model": "/m/VoxCPM2"}
    av = engines.build({"engine": "tts", "input": "/x/in.json", "output": "/x/a.wav", "seed": 1, "prompt": "hi"}, cfg)
    assert av == ["/v/bin/python", voice.__file__, "/x/in.json"]


def test_worker_request_design_and_clone():
    d = voice.request({"text": "สวัสดี", "instruct": "A warm female narrator", "seed": 3})
    assert d == {"text": "สวัสดี", "instruct": "A warm female narrator", "seed": 3}
    cl = voice.request({"text": "hi", "ref_audio": "/r.wav", "instruct": "ignored when cloning", "seed": 1})
    assert cl == {"text": "hi", "ref_audio": "/r.wav", "seed": 1}


def test_character_voice_design_clone_and_preview(c):
    pid, p = with_takes(c)
    cid = p["shots"][0]["character_id"]
    ch = c.put(f"/api/characters/{cid}/voice", json={"mode": "design", "instruct": "A calm young woman"}).json()
    assert ch["voice"]["mode"] == "design" and ch["voice"]["instruct"] == "A calm young woman"
    assert c.put(f"/api/characters/{cid}/voice", json={"mode": "x"}).status_code == 400
    r = c.post(f"/api/characters/{cid}/voice/ref", files={"file": ("nova.wav", b"RIFF....", "audio/wav")})
    assert r.status_code == 200 and r.json()["voice"]["mode"] == "clone" and r.json()["voice"]["ref"].endswith(".wav")
    bad = c.post(f"/api/characters/{cid}/voice/ref", files={"file": ("x.exe", b"MZ", "application/x")})
    assert bad.status_code == 400
    job = c.post(f"/api/characters/{cid}/voice/preview", json={"lang": "en"}).json()["job"]
    req = json.loads(open(job["input"]).read())
    assert req["ref_audio"].endswith(".wav") and req["text"]
    idle(c)
    assert c.get(f"/api/characters/{cid}").json()["voice"]["preview"].endswith(".wav")


def test_lines_saved_validated_and_kept_by_put_shots(c):
    pid, p = with_takes(c)
    s = p["shots"][0]
    lines = [{"speaker": "narrator", "lang": "th", "text": " วันหนึ่ง ", "offset": 0.3},
             {"speaker": s["character_id"], "lang": "en", "text": "Hello", "offset": 1}]
    got = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines", json=lines).json()
    ls = next(x for x in got["shots"] if x["id"] == s["id"])["lines"]
    assert [x["text"] for x in ls] == ["วันหนึ่ง", "Hello"] and all(x["id"] for x in ls)
    assert c.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
                 json=[{"speaker": "nobody", "lang": "th", "text": "x"}]).status_code == 400
    assert c.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
                 json=[{"speaker": "narrator", "lang": "fr", "text": "x"}]).status_code == 400
    shots = c.get(f"/api/projects/{pid}").json()["shots"]
    p2 = c.put(f"/api/projects/{pid}/shots", json=shots).json()
    assert len(p2["shots"][0]["lines"]) == 2


def test_line_voice_takes_pick_and_narrator(c):
    pid, p = with_takes(c)
    s = p["shots"][0]
    c.put(f"/api/projects/{pid}/narrator", json={"instruct": "A deep calm male narrator"})
    p = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
              json=[{"speaker": "narrator", "lang": "th", "text": "วันหนึ่ง"}]).json()
    lid = p["shots"][0]["lines"][0]["id"]
    jobs = c.post(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/voice", json={"count": 2}).json()["jobs"]
    assert len(jobs) == 2 and jobs[0]["engine"] == "tts"
    req = json.loads(open(jobs[0]["input"]).read())
    assert req["instruct"] == "A deep calm male narrator" and req["text"] == "วันหนึ่ง"
    idle(c)
    line = c.get(f"/api/projects/{pid}").json()["shots"][0]["lines"][0]
    assert len(line["takes"]) == 2 and line["take"] == line["takes"][0]["path"]
    assert line["takes"][0]["seconds"] == 1.5
    other = line["takes"][1]["path"]
    line = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/take", json={"path": other}).json()
    assert line["shots"][0]["lines"][0]["take"] == other
    assert c.put(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/take", json={"path": "x"}).status_code == 400


def test_voice_all_skips_voiced_lines(c):
    pid, p = with_takes(c)
    for s in p["shots"]:
        c.put(f"/api/projects/{pid}/shots/{s['id']}/lines", json=[{"speaker": "narrator", "lang": "en", "text": "a"}])
    first = c.post(f"/api/projects/{pid}/voice").json()["jobs"]
    assert len(first) == 2
    idle(c)
    assert c.post(f"/api/projects/{pid}/voice").json()["jobs"] == []


def test_export_spec_carries_voice_lines(c):
    pid, p = with_takes(c)
    s = p["shots"][1]
    c.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
          json=[{"speaker": "narrator", "lang": "th", "text": "วันหนึ่ง", "offset": 0.5}])
    lid = c.get(f"/api/projects/{pid}").json()["shots"][1]["lines"][0]["id"]
    c.post(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/voice", json={})
    idle(c)
    c.app_ref.state.queue.argv_for = lambda j: [sys.executable, FAKE, "--out", j["output"]]
    job = c.post(f"/api/projects/{pid}/export").json()["job"]
    spec = json.loads(open(job["input"]).read())
    assert len(spec["voices"]) == 1
    v = spec["voices"][0]
    assert v["clip"] == 1 and v["offset"] == 0.5 and v["path"].endswith(".wav")


def test_exporter_mixes_voice_with_delay_and_ducks_music():
    spec = {"clips": [{"path": "a.mp4", "duration": 4.0, "audio": False},
                      {"path": "b.mp4", "duration": 3.0, "audio": False}],
            "xfade": 0.5, "width": 512, "height": 320, "music": "m.mp3", "music_vol": 0.3, "output": "o.mp4",
            "voices": [{"path": "v1.wav", "clip": 1, "offset": 0.3}]}
    av = exporter.command(spec)
    fg = av[av.index("-filter_complex") + 1]
    assert "v1.wav" in av and "adelay=3800|3800" in fg  # clip 2 starts at 4.0 - 0.5, plus 0.3
    assert "sidechaincompress" in fg


def test_exporter_voice_without_music():
    spec = {"clips": [{"path": "a.mp4", "duration": 4.0, "audio": True}], "xfade": 0, "width": 512, "height": 320,
            "output": "o.mp4", "voices": [{"path": "v1.wav", "clip": 0, "offset": 0.3}]}
    fg = exporter.command(spec)[exporter.command(spec).index("-filter_complex") + 1]
    assert "adelay=300|300" in fg and "sidechaincompress" not in fg


def test_wav_seconds(tmp_path):
    f = tmp_path / "a.wav"
    w = wave.open(str(f), "wb")
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
    w.writeframes(struct.pack("<h", 0) * 12000)
    w.close()
    assert voice.wav_seconds(str(f)) == 1.5 and voice.wav_seconds(str(tmp_path / "nope.wav")) == 0.0


def test_trimmed_clip_voice_counts_from_untrimmed_start():
    spec = {"clips": [{"path": "a.mp4", "duration": 4.0, "audio": False, "start": 0},
                      {"path": "b.mp4", "duration": 4.0, "audio": False, "start": 1.5}],
            "xfade": 0, "width": 512, "height": 320, "output": "o.mp4",
            "voices": [{"path": "v1.wav", "clip": 1, "offset": 2.0}, {"path": "v2.wav", "clip": 1, "offset": 0.3}]}
    av = exporter.command(spec)
    fg = av[av.index("-filter_complex") + 1]
    assert "adelay=4500|4500" in fg  # clip 2 starts at 4.0 on the timeline; 2.0 - 1.5 into it
    assert "atrim=start=1.2" in fg and "adelay=4000|4000" in fg  # line starts before the cut: its head is dropped


def test_late_take_for_changed_text_is_dropped(c):
    pid, p = with_takes(c)
    s = p["shots"][0]
    p = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines", json=[{"speaker": "narrator", "lang": "th", "text": "เก่า"}]).json()
    lid = p["shots"][0]["lines"][0]["id"]
    c.app_ref.state.queue.argv_for = lambda j: [sys.executable, "-c", "import time;time.sleep(0.6);" + WAV_WRITER.replace(
        "sys.argv[1]", repr(j["output"])).replace("float(sys.argv[2])", "1.0")]
    c.post(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/voice", json={})
    c.put(f"/api/projects/{pid}/shots/{s['id']}/lines", json=[{"id": lid, "speaker": "narrator", "lang": "th", "text": "ใหม่"}])
    idle(c)
    line = c.get(f"/api/projects/{pid}").json()["shots"][0]["lines"][0]
    assert line["text"] == "ใหม่" and not line.get("take") and not line.get("takes")


def test_bad_offset_and_missing_speaker(c):
    pid, p = with_takes(c)
    s = p["shots"][0]
    r = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines", json=[{"speaker": "narrator", "lang": "th", "text": "a", "offset": "x"}])
    assert r.status_code == 400


# ---------- engine choice: VoxCPM2 (default) or Higgs ----------
def higgs_app(tmp_path, installed=True):
    hm = tmp_path / "higgs"
    if installed:
        hm.mkdir()
    return create_app({"data_dir": str(tmp_path / "data"), "higgs_model": str(hm)}, argv_for=argv,
                      translator=FakeTranslator())


@pytest.fixture
def h(tmp_path):
    with TestClient(higgs_app(tmp_path)) as cl:
        cl.app_ref = cl.app
        yield cl


def one_line(c, **kw):
    pid, p = with_takes(c)
    s = p["shots"][0]
    p = c.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
              json=[{"speaker": "narrator", "lang": "th", "text": "วันหนึ่ง", **kw}]).json()
    return pid, s["id"], p["shots"][0]["lines"][0]


def test_meta_lists_engines_and_project_defaults_to_voxcpm(h, tmp_path):
    m = h.get("/api/meta").json()
    assert m["tts_engines"]["voxcpm"]["installed"] is True and m["tts_engines"]["higgs"]["installed"] is True
    assert "anger" in m["higgs_emotions"] and len(m["higgs_emotions"]) == 21
    p = h.post("/api/projects", json={"name": "x", "style": "real"}).json()
    assert p["voice_engine"] == "voxcpm"


def test_higgs_greyed_out_when_missing(tmp_path):
    with TestClient(higgs_app(tmp_path, installed=False)) as cl:
        assert cl.get("/api/meta").json()["tts_engines"]["higgs"]["installed"] is False
        p = cl.post("/api/projects", json={"name": "x", "style": "real"}).json()
        assert cl.put(f"/api/projects/{p['id']}/voice_engine", json={"engine": "higgs"}).status_code == 400


def test_line_override_emotion_and_narrator_preview_as_reference(h):
    pid, sid, ln = one_line(h, engine="higgs", emotion="sadness")
    assert ln["engine"] == "higgs" and ln["emotion"] == "sadness"
    r = h.post(f"/api/projects/{pid}/shots/{sid}/lines/{ln['id']}/voice", json={})
    assert r.status_code == 400 and "ตัวอย่าง" in r.json()["detail"]  # Higgs clones the narrator's sample
    h.post(f"/api/projects/{pid}/narrator/preview", json={"lang": "th"})
    idle(h)
    job = h.post(f"/api/projects/{pid}/shots/{sid}/lines/{ln['id']}/voice", json={}).json()["jobs"][0]
    req = json.loads(open(job["input"]).read())
    assert req["engine"] == "higgs" and req["model"].endswith("higgs")
    assert req["text"] == "<|emotion:sadness|>วันหนึ่ง" and req["ref_audio"].endswith(".wav") and req["ref_text"]
    idle(h)
    line = h.get(f"/api/projects/{pid}").json()["shots"][0]["lines"][0]
    assert line["takes"][0]["engine"] == "higgs"
    assert h.put(f"/api/projects/{pid}/shots/{sid}/lines",
                 json=[{"speaker": "narrator", "lang": "th", "text": "x", "emotion": "joy"}]).status_code == 400


def test_project_engine_applies_to_lines_without_override(h):
    pid, sid, ln = one_line(h)
    h.post(f"/api/projects/{pid}/narrator/preview", json={})
    idle(h)
    assert h.put(f"/api/projects/{pid}/voice_engine", json={"engine": "higgs"}).json()["voice_engine"] == "higgs"
    job = h.post(f"/api/projects/{pid}/shots/{sid}/lines/{ln['id']}/voice", json={}).json()["jobs"][0]
    assert json.loads(open(job["input"]).read())["engine"] == "higgs"
    pid2, sid2, ln2 = pid, sid, h.put(f"/api/projects/{pid}/shots/{sid}/lines", json=[
        {"id": ln["id"], "speaker": "narrator", "lang": "th", "text": "วันหนึ่ง", "engine": "voxcpm"}]).json()
    job = h.post(f"/api/projects/{pid}/shots/{sid}/lines/{ln['id']}/voice", json={}).json()["jobs"][0]
    req = json.loads(open(job["input"]).read())
    assert req["engine"] == "voxcpm" and "instruct" in req and "ref_text" not in req


def test_higgs_clone_uses_cached_transcript_or_asks_worker(h):
    pid, p = with_takes(h)
    cid = p["shots"][0]["character_id"]
    ch = h.post(f"/api/characters/{cid}/voice/ref", files={"file": ("nova.wav", b"RIFF....", "audio/wav")}).json()
    s = p["shots"][0]
    p = h.put(f"/api/projects/{pid}/shots/{s['id']}/lines",
              json=[{"speaker": cid, "lang": "en", "text": "Hi", "engine": "higgs"}]).json()
    lid = p["shots"][0]["lines"][0]["id"]
    req = json.loads(open(h.post(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/voice", json={})
                          .json()["jobs"][0]["input"]).read())
    assert req["ref_audio"].endswith(".wav") and "ref_text" not in req and req["transcript_cache"].endswith(".txt")
    idle(h)
    open(req["transcript_cache"], "w").write("Hello, I'm NOVA.")
    req = json.loads(open(h.post(f"/api/projects/{pid}/shots/{s['id']}/lines/{lid}/voice", json={})
                          .json()["jobs"][0]["input"]).read())
    assert req["ref_text"] == "Hello, I'm NOVA."


def test_export_writes_higgs_credit_when_used(h):
    pid, sid, ln = one_line(h, engine="higgs")
    h.post(f"/api/projects/{pid}/narrator/preview", json={})
    idle(h)
    h.post(f"/api/projects/{pid}/shots/{sid}/lines/{ln['id']}/voice", json={})
    idle(h)
    h.app_ref.state.queue.argv_for = lambda j: [sys.executable, FAKE, "--out", j["output"]]
    spec = json.loads(open(h.post(f"/api/projects/{pid}/export").json()["job"]["input"]).read())
    assert "Boson AI's Higgs Audio" in spec["credits"]
    h.put(f"/api/projects/{pid}/edit", json={"higgs_credit": False})
    idle(h)
    spec = json.loads(open(h.post(f"/api/projects/{pid}/export").json()["job"]["input"]).read())
    assert not spec.get("credits")


def test_worker_request_for_higgs():
    r = voice.request({"engine": "higgs", "text": "<|emotion:anger|>No!", "ref_audio": "/r.wav", "ref_text": "hi",
                       "seed": 4, "instruct": "unused"})
    assert r == {"text": "<|emotion:anger|>No!", "ref_audio": "/r.wav", "ref_text": "hi", "seed": 4,
                 "temperature": 1.0, "max_new_tokens": 2048}


def test_changing_character_voice_clears_sample_used_by_higgs(h):
    pid, p = with_takes(h)
    cid = p["shots"][0]["character_id"]
    h.post(f"/api/characters/{cid}/voice/preview", json={"lang": "th"})
    idle(h)
    assert h.get(f"/api/characters/{cid}").json()["voice"]["preview"]
    ch = h.put(f"/api/characters/{cid}/voice", json={"mode": "design", "instruct": "A deep old man's voice"}).json()
    assert not ch["voice"].get("preview") and not ch["voice"].get("preview_text")


def test_worker_reads_cached_transcript_and_refuses_empty(tmp_path, monkeypatch):
    cache = tmp_path / "ref.txt"
    cache.write_text("Hello there.")
    assert voice.ref_text_for({"ref_audio": "r.wav", "transcript_cache": str(cache)}) == "Hello there."
    cache.write_text("  ")
    monkeypatch.setattr(voice, "transcribe", lambda *a: "")
    with pytest.raises(SystemExit):
        voice.ref_text_for({"ref_audio": "r.wav", "transcript_cache": str(cache), "whisper": "w"})
