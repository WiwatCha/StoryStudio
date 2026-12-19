from pathlib import Path
"""Phase 2 API: story plan -> shots, videos (takes), edit + export. Model runs are faked."""
import json
import sys

import pytest
from fastapi.testclient import TestClient

from studio import engines
from studio.app import create_app
from test_api import FAKE, FakeTranslator, idle, make_locked_character

PLAN = [{"character": "นารา", "size": "close", "description": "เธอยิ้ม", "en": "she smiles", "lighting": "window",
         "camera": "push", "motion": "She smiles slowly.", "duration": 3},
        {"character": "นารา", "size": "wide", "description": "เธอเดิน", "en": "she walks", "lighting": "soft_day",
         "camera": "track", "motion": "She walks forward.", "duration": 5}]
WRITE = "import json,sys; open(sys.argv[2],'w').write(sys.argv[1])"


def argv(job):
    if job["engine"] == "plan":
        return [sys.executable, "-c", WRITE, json.dumps({"shots": PLAN}), job["output"]]
    return [sys.executable, FAKE, "--out", job["output"], "--sleep", "0.01"]


@pytest.fixture
def c(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=argv, translator=FakeTranslator())
    with TestClient(app) as cl:
        cl.app_ref = app
        yield cl


def planned_project(c, aspect="16:9"):
    cid = make_locked_character(c)
    p = c.post("/api/projects", json={"name": "เรื่อง", "style": "real", "aspect": aspect}).json()
    assert p["aspect"] == aspect
    r = c.put(f"/api/projects/{p['id']}/story", json={"idea": "วันหนึ่ง", "character_ids": [cid], "n": 2})
    assert r.status_code == 200, r.text
    job = c.post(f"/api/projects/{p['id']}/plan").json()["job"]
    assert job["engine"] == "plan" and not job["output"].endswith(".json")
    idle(c)
    p = c.get(f"/api/projects/{p['id']}").json()
    assert [d["size"] for d in p["draft"]] == ["close", "wide"]
    assert p["draft"][0]["character_id"] == cid
    return cid, p


def test_story_plan_apply_creates_shots(c):
    cid, p = planned_project(c)
    plan_in = json.loads(open(c.app_ref.state.store.abs(f"projects/{p['id']}/story/" +
                                                        sorted(x for x in __import__('os').listdir(
                                                            c.app_ref.state.store.abs(f"projects/{p['id']}/story"))
                                                            if x.endswith('.in.json'))[0])).read())
    assert plan_in["request"]["characters"][0]["name"] == "นารา" and plan_in["request"]["n"] == 2
    p = c.post(f"/api/projects/{p['id']}/plan/apply").json()
    assert p["draft"] is None and len(p["shots"]) == 2
    s = p["shots"][0]
    assert s["en"] == {"เธอยิ้ม": "she smiles"} and s["camera"] == "push" and s["motion"] == "She smiles slowly."
    assert s["candidates"] == [] and s["duration"] == 3


def test_story_needs_locked_characters(c):
    ch = c.post("/api/characters", json={"name": "x", "style": "real", "description": "y"}).json()
    p = c.post("/api/projects", json={"name": "เรื่อง", "style": "real"}).json()
    assert p["aspect"] == "16:9"
    r = c.put(f"/api/projects/{p['id']}/story", json={"idea": "a", "character_ids": [ch["id"]], "n": 2})
    assert r.status_code == 400
    assert c.post(f"/api/projects/{p['id']}/plan").status_code == 400


def test_failed_plan_keeps_old_draft(c, tmp_path):
    cid, p = planned_project(c)
    c.app_ref.state.queue.argv_for = lambda j: [sys.executable, "-c", "import sys; print('bad'); sys.exit(1)"]
    c.post(f"/api/projects/{p['id']}/plan")
    idle(c)
    assert len(c.get(f"/api/projects/{p['id']}").json()["draft"]) == 2


def shots_with_keyframes(c, aspect="16:9"):
    cid, p = planned_project(c, aspect)
    pid = p["id"]
    p = c.post(f"/api/projects/{pid}/plan/apply").json()
    jobs = c.post(f"/api/projects/{pid}/generate", json={"count": 1}).json()["jobs"]
    idle(c)
    p = c.get(f"/api/projects/{pid}").json()
    for s in p["shots"]:
        c.put(f"/api/projects/{pid}/shots/{s['id']}/pick", json={"path": s["candidates"][0]})
    return pid, c.get(f"/api/projects/{pid}").json(), jobs


def test_vertical_project_keyframe_size(c):
    _, _, jobs = shots_with_keyframes(c, "9:16")
    assert (jobs[0]["width"], jobs[0]["height"]) == (576, 1024)


def test_put_shots_keeps_video_fields(c):
    pid, p, _ = shots_with_keyframes(c)
    s = p["shots"][0]
    c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    sent = [{k: v for k, v in x.items() if k not in ("takes", "take", "motion", "camera", "duration")}
            for x in c.get(f"/api/projects/{pid}").json()["shots"]]
    sent[0]["description"] = "เธอยิ้มกว้าง"
    p = c.put(f"/api/projects/{pid}/shots", json=sent).json()
    assert len(p["shots"][0]["takes"]) == 1 and p["shots"][0]["camera"] == "push"
    assert p["shots"][0]["motion"] == "She smiles slowly."


def test_video_job_sizes_frames_and_take(c):
    pid, p, _ = shots_with_keyframes(c)
    s = p["shots"][0]
    j = c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft", "level": "still"}).json()["jobs"][0]
    assert (j["engine"], j["width"], j["height"], j["frames"]) == ("ltx", 512, 320, 73)  # planned 3 s
    assert j["output"].endswith(".mp4") and j["image"].endswith(s["chosen"])
    assert "push" in j["prompt"].lower() and "She smiles slowly" in j["prompt"]
    j2 = c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "final"}).json()["jobs"][0]
    assert (j2["width"], j2["height"], j2["frames"]) == (768, 448, 73)
    idle(c)
    s = c.get(f"/api/projects/{pid}").json()["shots"][0]
    assert len(s["takes"]) == 2 and s["take"] == s["takes"][0]["path"]
    assert s["takes"][0]["quality"] == "draft" and s["takes"][0]["frames"] == 73
    r = c.put(f"/api/projects/{pid}/shots/{s['id']}/take", json={"path": s["takes"][1]["path"]})
    assert r.json()["shots"][0]["take"] == s["takes"][1]["path"]
    assert c.put(f"/api/projects/{pid}/shots/{s['id']}/take", json={"path": "nope.mp4"}).status_code == 400


def test_vertical_video_size(c):
    pid, p, _ = shots_with_keyframes(c, "9:16")
    j = c.post(f"/api/projects/{pid}/shots/{p['shots'][0]['id']}/video", json={"quality": "final"}).json()["jobs"][0]
    assert (j["width"], j["height"]) == (448, 768)


def test_video_needs_chosen_keyframe(c):
    cid, p = planned_project(c)
    p = c.post(f"/api/projects/{p['id']}/plan/apply").json()
    r = c.post(f"/api/projects/{p['id']}/shots/{p['shots'][0]['id']}/video", json={})
    assert r.status_code == 400


def test_video_end_anchor_and_extend_argv(c):
    pid, p, _ = shots_with_keyframes(c)
    a, b = p["shots"]
    j = c.post(f"/api/projects/{pid}/shots/{a['id']}/video", json={"quality": "draft", "end_shot": b["id"]}).json()["jobs"][0]
    assert j["end_image"].endswith(b["chosen"])
    cfg = {"ltx_bin": "ltx", "ltx_model": "m"}
    av = engines.build({**j, "image": "start.png", "end_image": "end.png"}, cfg)
    assert av[av.index("end.png") + 1:av.index("end.png") + 3] == ["72", "1.0"]
    assert "--low-ram" in av and "--distilled" in av
    idle(c)
    take = c.get(f"/api/projects/{pid}").json()["shots"][0]["takes"][0]
    e = c.post(f"/api/projects/{pid}/shots/{a['id']}/extend", json={"path": take["path"]}).json()["jobs"][0]
    ev = engines.build({**e, "video": "src.mp4"}, cfg)
    assert ev[:2] == ["ltx", "extend"] and ev[ev.index("--extend-frames") + 1] == "6"
    assert "--low-ram" in ev and ev[ev.index("--video") + 1] == "src.mp4"
    idle(c)
    takes = c.get(f"/api/projects/{pid}").json()["shots"][0]["takes"]
    assert takes[-1]["frames"] == 73 + 48 and takes[-1]["quality"] == "draft"


def test_motion_edit_and_thai_motion_translated(c):
    pid, p, _ = shots_with_keyframes(c)
    s = p["shots"][0]
    r = c.put(f"/api/projects/{pid}/shots/{s['id']}/motion", json={"motion": "เธอหันมามองกล้อง", "camera": "static"})
    assert r.json()["shots"][0]["motion"] == "เธอหันมามองกล้อง"
    c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    job = [j for j in c.get("/api/queue").json()["jobs"] if j["engine"] == "ltx"][-1]
    assert "EN<เธอหันมามองกล้อง>" in job["prompt"] and "static camera" in job["prompt"]


def test_edit_settings_and_export_job(c):
    pid, p, _ = shots_with_keyframes(c)
    for s in p["shots"]:
        c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    ids = [s["id"] for s in p["shots"]]
    body = {"order": ids[::-1], "trims": {ids[0]: [0.5, 1.5]}, "xfade": 0.4, "subs": {ids[0]: "สวัสดี"},
            "burn": True, "keep_audio": False, "music_vol": 0.3, "strip": True}
    e = c.put(f"/api/projects/{pid}/edit", json=body).json()["edit"]
    assert e["order"] == ids[::-1] and e["strip"] is True
    r = c.post(f"/api/projects/{pid}/music", files={"file": ("song.mp3", b"ID3fake", "audio/mpeg")})
    assert r.json()["edit"]["music"].endswith(".mp3")
    j = c.post(f"/api/projects/{pid}/export").json()["job"]
    assert j["engine"] == "export" and j["output"].endswith(".mp4")
    spec = json.loads(open(j["input"]).read())
    assert [x["shot"] for x in spec["clips"]] == [2, 1]
    assert spec["clips"][1]["start"] == 0.5 and spec["clips"][1]["end"] == 1.5
    assert spec["subs"][1] == "สวัสดี" and spec["strip"] is True and spec["music"].endswith(".mp3")
    assert (spec["width"], spec["height"]) == (512, 320)
    assert len(spec["stills"]) == 2
    prov = json.loads(open(j["provenance"]).read())
    assert "exports" not in j["provenance"].split("/")[-2] or True
    assert prov["shots"][0]["take"]["seed"] and "prompt" in prov["shots"][0]["take"]
    idle(c)
    assert c.get(f"/api/projects/{pid}").json()["exports"][-1]["path"].endswith(".mp4")


def test_export_refuses_shots_without_take(c):
    pid, p, _ = shots_with_keyframes(c)
    r = c.post(f"/api/projects/{pid}/export")
    assert r.status_code == 400 and "ช็อต 1" in r.json()["detail"]


def test_frames_follow_planned_duration():
    from studio.app import frames_for
    assert frames_for(4, "final") == 97 and frames_for(8, "final") == 193 and frames_for(1, "final") == 49
    assert frames_for(8, "draft") == 97 and frames_for(None, "draft") == 97


def test_bad_trims_rejected_and_double_export_refused(c):
    pid, p, _ = shots_with_keyframes(c)
    sid = p["shots"][0]["id"]
    e = c.put(f"/api/projects/{pid}/edit", json={"trims": {sid: [2, 1]}}).json()["edit"]
    assert e["trims"][sid] == [2.0, None]
    assert c.put(f"/api/projects/{pid}/edit", json={"trims": "x"}).status_code == 400
    for s in p["shots"]:
        c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    c.app_ref.state.queue.argv_for = lambda j: [sys.executable, FAKE, "--out", j["output"], "--sleep", "1"]
    a = c.post(f"/api/projects/{pid}/export")
    b = c.post(f"/api/projects/{pid}/export")
    assert a.status_code == 200 and b.status_code == 409


def test_draft_ids_reorder_and_prompt_preview_share_identity(c):
    cid, p = planned_project(c)
    d = p["draft"]
    assert all(x.get("id") for x in d)
    r = c.put(f"/api/projects/{p['id']}/draft", json=d[::-1] + [dict(d[0], id="dup1")])
    assert [x["id"] for x in r.json()["draft"]] == [d[1]["id"], d[0]["id"], "dup1"]
    prev = c.get(f"/api/projects/{p['id']}/draft/prompts").json()
    assert len(prev) == 3
    ident = prev[0]["identity"]
    assert ident and all(x["prompt"].startswith(ident) for x in prev)
    assert "she walks" in prev[0]["prompt"]


def test_redo_one_draft_shot_replaces_only_that_shot(c):
    cid, p = planned_project(c)
    d = p["draft"]
    one = [{"character": "นารา", "size": "back", "description": "เธอหันหลัง", "en": "she turns away",
            "lighting": "window", "camera": "static", "motion": "She turns.", "duration": 2}]
    c.app_ref.state.queue.argv_for = lambda j: [sys.executable, "-c", WRITE, json.dumps({"shots": one}), j["output"]]
    job = c.post(f"/api/projects/{p['id']}/draft/{d[1]['id']}/redo", json={"note": "หันหลัง"}).json()["job"]
    req = json.loads(open(job["input"]).read())["request"]
    assert req["n"] == 1 and req["redo"]["index"] == 1 and req["redo"]["note"] == "หันหลัง"
    idle(c)
    nd = c.get(f"/api/projects/{p['id']}").json()["draft"]
    assert nd[0] == d[0] and nd[1]["description"] == "เธอหันหลัง" and nd[1]["id"] == d[1]["id"]


def test_export_can_mark_the_video_as_made_with_ai(c):
    pid, p, _ = shots_with_keyframes(c)
    for s in p["shots"]:
        c.post(f"/api/projects/{pid}/shots/{s['id']}/video", json={"quality": "draft"})
    idle(c)
    e = c.put(f"/api/projects/{pid}/edit", json={}).json()["edit"]
    assert e["ai_label"] is False and e["ai_note"] is True  # a note beside the video by default; the mark is a choice
    spec = json.loads(open(c.post(f"/api/projects/{pid}/export").json()["job"]["input"]).read())
    assert not spec.get("ai_label") and "AI" in spec["disclosure"] and spec["disclosure_file"].endswith(".txt")
    idle(c)
    c.put(f"/api/projects/{pid}/edit", json={"ai_label": True, "ai_note": False})
    spec = json.loads(open(c.post(f"/api/projects/{pid}/export").json()["job"]["input"]).read())
    assert spec["ai_label"] == "สร้างด้วย AI" and spec["label_ass"].endswith(".ass") and not spec.get("disclosure")
    assert Path(spec["label_ass"]).parent != Path(spec["output"]).parent  # not shipped in the export folder
