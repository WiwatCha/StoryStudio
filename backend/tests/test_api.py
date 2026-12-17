import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app

FAKE = str(Path(__file__).with_name("fake_engine.py"))


def fake_argv(job):
    return [sys.executable, FAKE, "--out", job["output"], "--sleep", "0.01"]


class FakeTranslator:
    """Stands in for LM Studio: every Thai text gets an English stand-in."""
    def __init__(self, works=True):
        self.calls, self.works = [], works

    def translate_many(self, texts, looks=()):
        allt = list(looks) + list(texts)
        self.calls.append(allt)
        return {t: f"EN<{t}>" for t in allt} if self.works else {}


@pytest.fixture
def client(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv, translator=FakeTranslator())
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def idle(c, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get("/api/queue").json()
        if s["current"] is None and s["queued"] == 0:
            return s
        time.sleep(0.05)
    raise AssertionError("queue never idle")


def make_locked_character(c):
    ch = c.post("/api/characters", json={"name": "นารา", "style": "real",
                                         "description": "young woman with two hair buns"}).json()
    cid = ch["id"]
    assert len(c.post(f"/api/characters/{cid}/hero", json={"count": 2}).json()["jobs"]) == 2
    idle(c)
    ch = c.get(f"/api/characters/{cid}").json()
    assert len(ch["hero_candidates"]) == 2
    assert c.put(f"/api/characters/{cid}/hero", json={"path": ch["hero_candidates"][1]}).status_code == 200
    jobs = c.post(f"/api/characters/{cid}/sheet", json={}).json()["jobs"]
    assert [j["target"]["view"] for j in jobs] == ["threeq", "side", "full", "back"]
    assert jobs[3]["refs"][-1].endswith("full_s201.png")
    idle(c)
    ch = c.get(f"/api/characters/{cid}").json()
    assert set(ch["views"]) == {"threeq", "side", "full", "back"}
    assert c.post(f"/api/characters/{cid}/lock").status_code == 200
    return cid


def test_character_flow_and_lock_blocks_changes(client):
    cid = make_locked_character(client)
    r = client.post(f"/api/characters/{cid}/views/side/reroll", json={})
    assert r.status_code == 409 and "ล็อก" in r.json()["detail"]
    assert client.post(f"/api/characters/{cid}/hero", json={"count": 1}).status_code == 409


def test_reroll_single_view_before_lock(client):
    ch = client.post("/api/characters", json={"name": "a", "style": "anime", "description": "girl"}).json()
    cid = ch["id"]
    client.post(f"/api/characters/{cid}/hero", json={"count": 1}); idle(client)
    hero = client.get(f"/api/characters/{cid}").json()["hero_candidates"][0]
    client.put(f"/api/characters/{cid}/hero", json={"path": hero})
    client.post(f"/api/characters/{cid}/sheet", json={}); idle(client)
    old = client.get(f"/api/characters/{cid}").json()["views"]["side"]
    jobs = client.post(f"/api/characters/{cid}/views/side/reroll", json={}).json()["jobs"]
    assert len(jobs) == 1
    idle(client)
    assert client.get(f"/api/characters/{cid}").json()["views"]["side"] != old


def test_lock_requires_full_sheet(client):
    cid = client.post("/api/characters", json={"name": "a", "style": "real", "description": "x"}).json()["id"]
    assert client.post(f"/api/characters/{cid}/lock").status_code == 400


def test_upload_refs_sets_hero(client):
    cid = client.post("/api/characters", json={"name": "f", "style": "anime", "description": ""}).json()["id"]
    files = [("files", ("a.png", b"\x89PNG fake", "image/png")), ("files", ("b.jpg", b"jpg", "image/jpeg"))]
    ch = client.post(f"/api/characters/{cid}/refs", files=files).json()
    assert len(ch["refs"]) == 2 and ch["hero"] == ch["refs"][0]


def test_storyboard_generate_and_pick(client):
    cid = make_locked_character(client)
    pid = client.post("/api/projects", json={"name": "คาเฟ่", "style": "real"}).json()["id"]
    shots = [{"character_id": cid, "size": s, "description": "เดินย้อนแสง" if s == "wide" else "ยิ้ม",
              "lighting": "golden_side", "extra": ""} for s in ("close", "medium", "wide", "back", "close", "medium")]
    p = client.put(f"/api/projects/{pid}/shots", json=shots).json()
    assert [s["warning"] for s in p["shots"]] == [False, False, True, False, False, False]
    jobs = client.post(f"/api/projects/{pid}/generate", json={"count": 2}).json()["jobs"]
    assert len(jobs) == 12
    close_refs = [Path(r).name for r in jobs[0]["refs"]]
    back_refs = [Path(r).name for r in jobs[6]["refs"]]
    assert close_refs[1].startswith("threeq") and len(back_refs) == 3 and back_refs[1].startswith("back")
    assert jobs[0]["width"] == 1024 and jobs[0]["height"] == 576
    idle(client)
    # second press does not duplicate shots that already have candidates
    assert client.post(f"/api/projects/{pid}/generate", json={"count": 2}).json()["jobs"] == []
    p = client.get(f"/api/projects/{pid}").json()
    s0 = p["shots"][0]
    assert len(s0["candidates"]) == 2
    assert client.put(f"/api/projects/{pid}/shots/{s0['id']}/pick", json={"path": s0["candidates"][1]}).status_code == 200
    assert client.get(f"/api/projects/{pid}").json()["shots"][0]["chosen"] == s0["candidates"][1]


def test_edit_by_words_reroll(client):
    cid = make_locked_character(client)
    pid = client.post("/api/projects", json={"name": "p", "style": "real"}).json()["id"]
    p = client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "medium",
                                                         "description": "d", "lighting": "window"}]).json()
    sid = p["shots"][0]["id"]
    jobs = client.post(f"/api/projects/{pid}/shots/{sid}/reroll", json={"extra": "ถือร่มสีแดง", "count": 1}).json()["jobs"]
    assert "ถือร่มสีแดง" in jobs[0]["prompt"]


def test_generate_refuses_unlocked_character(client):
    cid = client.post("/api/characters", json={"name": "a", "style": "real", "description": "x"}).json()["id"]
    pid = client.post("/api/projects", json={"name": "p", "style": "real"}).json()["id"]
    client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "close", "description": "d",
                                                    "lighting": "window"}])
    r = client.post(f"/api/projects/{pid}/generate", json={"count": 1})
    assert r.status_code == 400 and "ล็อก" in r.json()["detail"]


def test_bad_shot_size_rejected(client):
    pid = client.post("/api/projects", json={"name": "p", "style": "real"}).json()["id"]
    r = client.put(f"/api/projects/{pid}/shots", json=[{"character_id": "x", "size": "huge", "description": "d",
                                                        "lighting": "window"}])
    assert r.status_code == 400


def test_meta_and_cancel(client):
    m = client.get("/api/meta").json()
    assert m["sizes"]["back"] == "ด้านหลัง" and "night_city" in m["lighting"]
    assert client.delete("/api/jobs/nope").status_code == 404


def test_sheet_prompts_carry_description(client):
    cid = client.post("/api/characters", json={"name": "a", "style": "real", "description": "ใส่คาร์ดิแกนสีครีม"}).json()["id"]
    client.post(f"/api/characters/{cid}/hero", json={"count": 1}); idle(client)
    hero = client.get(f"/api/characters/{cid}").json()["hero_candidates"][0]
    client.put(f"/api/characters/{cid}/hero", json={"path": hero})
    jobs = client.post(f"/api/characters/{cid}/sheet", json={}).json()["jobs"]
    assert all(j["prompt"].startswith("ใส่คาร์ดิแกนสีครีม") for j in jobs)
    idle(client)


def test_ui_page_is_not_cached(tmp_path):
    ui = tmp_path / "dist"
    ui.mkdir()
    (ui / "index.html").write_text("<html>ui</html>")
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv, ui_dir=ui)
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200 and "ui" in r.text
        assert r.headers["cache-control"] == "no-cache"


def slow_argv(job):
    return [sys.executable, FAKE, "--out", job["output"], "--sleep", "0.3"]


@pytest.fixture
def slow_client(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=slow_argv)
    with TestClient(app) as c:
        yield c


def hero_ready(c, style="real"):
    cid = c.post("/api/characters", json={"name": "a", "style": style, "description": "x"}).json()["id"]
    c.post(f"/api/characters/{cid}/hero", json={"count": 2}); idle(c)
    cands = c.get(f"/api/characters/{cid}").json()["hero_candidates"]
    c.put(f"/api/characters/{cid}/hero", json={"path": cands[0]})
    return cid, cands


def test_double_press_sheet_never_reuses_output_paths(slow_client):
    cid, _ = hero_ready(slow_client)
    a = slow_client.post(f"/api/characters/{cid}/sheet", json={}).json()["jobs"]
    b = slow_client.post(f"/api/characters/{cid}/sheet", json={}).json()["jobs"]
    outs = [j["output"] for j in a + b]
    assert len(set(outs)) == len(outs)
    idle(slow_client)


def test_concurrent_generate_presses_queue_each_shot_once(client):
    import threading
    cid = make_locked_character(client)
    pid = client.post("/api/projects", json={"name": "p", "style": "real"}).json()["id"]
    client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "medium", "description": "d",
                                                    "lighting": "window"}] * 3)
    results = []
    ts = [threading.Thread(target=lambda: results.append(
        client.post(f"/api/projects/{pid}/generate", json={"count": 2}).json()["jobs"])) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sum(len(r) for r in results) == 6
    idle(client)
    shots = client.get(f"/api/projects/{pid}").json()["shots"]
    assert all(len(s["candidates"]) == len(set(s["candidates"])) == 2 for s in shots)


def test_changing_hero_discards_old_sheet_results(slow_client):
    cid, cands = hero_ready(slow_client)
    slow_client.post(f"/api/characters/{cid}/sheet", json={})
    slow_client.put(f"/api/characters/{cid}/hero", json={"path": cands[1]})
    idle(slow_client)
    assert slow_client.get(f"/api/characters/{cid}").json()["views"] == {}


def test_lock_refused_while_views_pending(slow_client):
    cid, _ = hero_ready(slow_client)
    slow_client.post(f"/api/characters/{cid}/sheet", json={}); idle(slow_client)
    slow_client.post(f"/api/characters/{cid}/views/side/reroll", json={})
    r = slow_client.post(f"/api/characters/{cid}/lock")
    assert r.status_code == 409
    idle(slow_client)


def test_second_app_on_same_data_dir_refuses(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv)
    with TestClient(app):
        with pytest.raises(RuntimeError, match="เปิดอยู่แล้ว"):
            with TestClient(create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv)):
                pass


def _finish_job_inside_next_update(client, pid, sid, rel):
    """Simulate a shot job finishing between a handler's read and its write."""
    store = client.app_ref.state.store
    orig = store.update
    fired = []

    def update(kind, oid, fn):
        if kind == "projects" and not fired:
            fired.append(1)

            def add(p):
                for s in p["shots"]:
                    if s["id"] == sid:
                        s["candidates"].append(rel)
            orig(kind, oid, add)
        return orig(kind, oid, fn)
    store.update = update


@pytest.mark.parametrize("action", ["put_shots", "reroll_extra"])
def test_shot_edits_never_drop_a_finished_image(client, action):
    cid = make_locked_character(client)
    pid = client.post("/api/projects", json={"name": "p", "style": "real"}).json()["id"]
    p = client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "medium", "description": "d",
                                                         "lighting": "window"}]).json()
    sid = p["shots"][0]["id"]
    _finish_job_inside_next_update(client, pid, sid, "projects/x/new.png")
    if action == "put_shots":
        client.put(f"/api/projects/{pid}/shots", json=[{**p["shots"][0], "description": "changed"}])
    else:
        client.post(f"/api/projects/{pid}/shots/{sid}/reroll", json={"extra": "ร่มแดง", "count": 1})
    idle(client)
    s = client.get(f"/api/projects/{pid}").json()["shots"][0]
    assert "projects/x/new.png" in s["candidates"]


def test_edit_engine_defaults_to_flux3_and_fast_option_is_flux2(client):
    m = client.get("/api/meta").json()
    assert m["edit_engines"] == {"flux3": "แม่นยำ (FLUX 3)", "flux2": "เร็ว (FLUX.2)"}
    assert m["edit_engine"] == "flux3"
    ch = client.post("/api/characters", json={"name": "A", "style": "real", "description": "d"}).json()
    cid = ch["id"]
    client.post(f"/api/characters/{cid}/hero", json={"count": 1}); idle(client)
    hero = client.get(f"/api/characters/{cid}").json()["hero_candidates"][0]
    client.put(f"/api/characters/{cid}/hero", json={"path": hero})
    jobs = client.post(f"/api/characters/{cid}/sheet", json={}).json()["jobs"]
    # FLUX 3 copies the full-body ref verbatim for the back view (front-facing), so back always uses FLUX.2
    assert {j["target"]["view"]: j["engine"] for j in jobs} == {
        "threeq": "flux3", "side": "flux3", "full": "flux3", "back": "flux2"}
    idle(client)
    j = client.post(f"/api/characters/{cid}/views/side/reroll", json={"engine": "flux2"}).json()["jobs"][0]
    assert j["engine"] == "flux2"
    idle(client)
    j = client.post(f"/api/characters/{cid}/views/back/reroll", json={"engine": "flux3"}).json()["jobs"][0]
    assert j["engine"] == "flux2"
    assert client.post(f"/api/characters/{cid}/views/side/reroll", json={"engine": "zimage"}).status_code == 400
    idle(client)


def test_shots_use_chosen_engine(client):
    cid = make_locked_character(client)
    p = client.post("/api/projects", json={"name": "P", "style": "real"}).json()
    client.put(f"/api/projects/{p['id']}/shots", json=[
        {"character_id": cid, "size": "close", "description": "smiles", "lighting": "soft_day"}])
    jobs = client.post(f"/api/projects/{p['id']}/generate", json={"count": 1, "engine": "flux2"}).json()["jobs"]
    assert [j["engine"] for j in jobs] == ["flux2"]
    idle(client)
    sid = client.get(f"/api/projects/{p['id']}").json()["shots"][0]["id"]
    jobs = client.post(f"/api/projects/{p['id']}/shots/{sid}/reroll", json={"count": 1}).json()["jobs"]
    assert [j["engine"] for j in jobs] == ["flux3"]
    idle(client)


def thai_board(c, translator):
    c.app_ref.state.translator = translator
    cid = make_locked_character(c)
    p = c.post("/api/projects", json={"name": "P", "style": "anime"}).json()
    c.put(f"/api/projects/{p['id']}/shots", json=[
        {"character_id": cid, "size": "wide", "description": "เธอเดิน", "lighting": "soft_day"},
        {"character_id": cid, "size": "back", "description": "มองปราสาท", "lighting": "soft_day"}])
    return p["id"]


def test_thai_shots_are_translated_once_before_the_image_model_runs(client):
    tr = FakeTranslator()
    pid = thai_board(client, tr)
    client.post(f"/api/projects/{pid}/generate", json={"count": 2})
    idle(client)
    assert tr.calls == [["เธอเดิน", "มองปราสาท"]]  # one LM Studio load for the whole board
    shots = client.get(f"/api/projects/{pid}").json()["shots"]
    assert shots[0]["en"] == {"เธอเดิน": "EN<เธอเดิน>"}
    prompts_run = [j["prompt"] for j in client.get("/api/queue").json()["jobs"] if j["label"].startswith("ช็อต")]
    assert len(prompts_run) == 4 and all("EN<" in x and "เธอเดิน," not in x for x in prompts_run)


def test_edited_english_is_kept_and_used(client):
    tr = FakeTranslator()
    pid = thai_board(client, tr)
    shots = client.get(f"/api/projects/{pid}").json()["shots"]
    shots[0]["en"] = {"เธอเดิน": "she strolls with a staff"}
    client.put(f"/api/projects/{pid}/shots", json=shots)
    sid = shots[0]["id"]
    client.post(f"/api/projects/{pid}/shots/{sid}/reroll", json={"count": 1})
    idle(client)
    job = [j for j in client.get("/api/queue").json()["jobs"] if j["label"].startswith("ช็อต")][-1]
    assert "she strolls with a staff" in job["prompt"]
    assert tr.calls == [["มองปราสาท"]]  # only the untranslated shot goes to LM Studio
    # changing the Thai text drops the old English
    shots = client.get(f"/api/projects/{pid}").json()["shots"]
    shots[0]["description"] = "เธอวิ่ง"
    assert client.put(f"/api/projects/{pid}/shots", json=shots).json()["shots"][0]["en"] == {}


def test_lm_studio_down_keeps_thai_and_still_makes_the_image(client):
    pid = thai_board(client, FakeTranslator(works=False))
    client.post(f"/api/projects/{pid}/generate", json={"count": 1})
    idle(client)
    jobs = [j for j in client.get("/api/queue").json()["jobs"] if j["label"].startswith("ช็อต")]
    assert [j["status"] for j in jobs] == ["done", "done"] and "เธอเดิน" in jobs[0]["prompt"]


TH_LOOK = "ผู้หญิงผมม่วงยาว"


def thai_character(c, translator, lock=True):
    c.app_ref.state.translator = translator
    cid = c.post("/api/characters", json={"name": "เฟิร์น", "style": "anime", "description": TH_LOOK}).json()["id"]
    c.post(f"/api/characters/{cid}/hero", json={"count": 1}); idle(c)
    hero = c.get(f"/api/characters/{cid}").json()["hero_candidates"][0]
    c.put(f"/api/characters/{cid}/hero", json={"path": hero})
    c.post(f"/api/characters/{cid}/sheet", json={}); idle(c)
    if lock:
        assert c.post(f"/api/characters/{cid}/lock").status_code == 200
    return cid


def ran(c, label_start):
    return [j for j in c.get("/api/queue").json()["jobs"] if j["label"].startswith(label_start)]


def test_thai_character_look_is_translated_for_face_and_sheet(client):
    tr = FakeTranslator()
    cid = thai_character(client, tr, lock=False)
    assert tr.calls == [[TH_LOOK]]  # translated once (first face job), then cached on the character
    assert client.get(f"/api/characters/{cid}").json()["en"] == {TH_LOOK: f"EN<{TH_LOOK}>"}
    jobs = ran(client, "เฟิร์น")
    assert len(jobs) == 5 and all(f"EN<{TH_LOOK}>" in j["prompt"] and TH_LOOK + "." not in j["prompt"] for j in jobs)


def test_shots_use_english_look_and_one_batch_for_new_text(client):
    tr = FakeTranslator()
    cid = thai_character(client, tr)
    p = client.post("/api/projects", json={"name": "P", "style": "anime"}).json()
    client.put(f"/api/projects/{p['id']}/shots", json=[
        {"character_id": cid, "size": "wide", "description": "เธอเดิน", "lighting": "soft_day"}])
    client.post(f"/api/projects/{p['id']}/generate", json={"count": 1}); idle(client)
    assert tr.calls == [[TH_LOOK], ["เธอเดิน"]]
    shot = ran(client, "ช็อต")[-1]
    assert f"EN<{TH_LOOK}>" in shot["prompt"] and "EN<เธอเดิน>" in shot["prompt"]


def test_english_look_editable_on_a_locked_character(client):
    tr = FakeTranslator()
    cid = thai_character(client, tr)
    r = client.put(f"/api/characters/{cid}/english", json={"english": " girl with long purple hair "})
    assert r.status_code == 200 and r.json()["en"] == {TH_LOOK: "girl with long purple hair"}
    p = client.post("/api/projects", json={"name": "P", "style": "anime"}).json()
    client.put(f"/api/projects/{p['id']}/shots", json=[
        {"character_id": cid, "size": "close", "description": "smiles", "lighting": "soft_day"}])
    client.post(f"/api/projects/{p['id']}/generate", json={"count": 1}); idle(client)
    assert "girl with long purple hair" in ran(client, "ช็อต")[-1]["prompt"]
    # clearing it means: translate again next time
    assert client.put(f"/api/characters/{cid}/english", json={"english": ""}).json()["en"] == {}


def test_character_look_stays_thai_when_lm_studio_is_off(client):
    thai_character(client, FakeTranslator(works=False), lock=False)
    jobs = ran(client, "เฟิร์น")
    assert [j["status"] for j in jobs] == ["done"] * 5 and all(TH_LOOK in j["prompt"] for j in jobs)


def test_cancel_all_and_settings(slow_client):
    c = slow_client
    cid, _ = hero_ready(c)
    c.post(f"/api/characters/{cid}/hero", json={"count": 3})
    r = c.delete("/api/jobs")
    assert r.status_code == 200 and r.json()["cancelled"] >= 3
    assert c.get("/api/settings").json()["notify"] is True
    assert c.put("/api/settings", json={"notify": False}).json()["notify"] is False
    assert c.get("/api/settings").json()["notify"] is False
