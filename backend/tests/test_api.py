import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app

FAKE = str(Path(__file__).with_name("fake_engine.py"))


def fake_argv(job):
    return [sys.executable, FAKE, "--out", job["output"], "--sleep", "0.01"]


@pytest.fixture
def client(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv)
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
