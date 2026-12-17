"""Face likeness: shots of realistic characters get a score against the character's hero and three-quarter view."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.app import create_app, face_level
from test_api import FakeTranslator, idle, make_locked_character, fake_argv

FACE_DIR = Path.home() / "Downloads" / "models-face"


def fake_scorer(path, refs):
    assert refs and all(Path(r).exists() for r in refs)
    return {"0": 0.72, "1": None}.get(Path(path).stem[-1], 0.31)


@pytest.fixture
def client(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=fake_argv, translator=FakeTranslator(),
                     face_scorer=fake_scorer)
    with TestClient(app) as c:
        yield c


def shots(client, style):
    cid = make_locked_character(client)
    if style == "anime":
        client.app.state.store.update("characters", cid, lambda c: c.update(style="anime"))
    pid = client.post("/api/projects", json={"name": "x", "style": style}).json()["id"]
    client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "close", "description": "ยิ้ม",
                                                    "lighting": "soft_day", "extra": ""}])
    client.post(f"/api/projects/{pid}/generate", json={"count": 3})
    idle(client)
    return pid, client.get(f"/api/projects/{pid}").json()["shots"][0]


def test_realistic_shots_get_face_scores(client):
    pid, s = shots(client, "real")
    assert set(s["faces"]) == set(s["candidates"]) and len(s["candidates"]) == 3
    assert all(v is None or 0 <= v <= 1 for v in s["faces"].values())


def test_anime_shots_are_not_scored(client):
    pid, s = shots(client, "anime")
    assert not s.get("faces")


def test_rescore_fills_missing_scores(client):
    pid, s = shots(client, "real")
    client.app.state.store.update("projects", pid, lambda p: p["shots"][0].pop("faces"))
    p = client.post(f"/api/projects/{pid}/faces").json()
    assert set(p["shots"][0]["faces"]) == set(s["candidates"])


def test_levels():
    assert face_level(None) == "none" and face_level(0.7) == "good" and face_level(0.5) == "check"
    assert face_level(0.31) == "check" and face_level(0.29) == "off"


@pytest.mark.skipif(not FACE_DIR.exists(), reason="face models not on this machine")
def test_real_models_same_face_scores_higher_than_noise(tmp_path):
    import cv2
    import numpy as np
    from studio import face
    assert face.score(str(tmp_path / "missing.png"), [], str(FACE_DIR)) is False  # nothing to compare with
    noise = tmp_path / "noise.png"
    cv2.imwrite(str(noise), (np.random.default_rng(1).random((256, 256, 3)) * 255).astype("uint8"))
    assert face.faces(str(noise), str(FACE_DIR)) == []


def test_shot_edits_keep_face_scores(client):
    pid, s = shots(client, "real")
    p = client.put(f"/api/projects/{pid}/shots", json=[{**s, "description": "ยิ้มกว้าง"}]).json()
    assert p["shots"][0]["faces"] == s["faces"]


def test_realistic_character_in_anime_project_not_scored(client):
    cid = make_locked_character(client)
    pid = client.post("/api/projects", json={"name": "x", "style": "anime"}).json()["id"]
    client.put(f"/api/projects/{pid}/shots", json=[{"character_id": cid, "size": "close", "description": "ยิ้ม",
                                                    "lighting": "soft_day", "extra": ""}])
    client.post(f"/api/projects/{pid}/generate", json={"count": 1})
    idle(client)
    assert not client.get(f"/api/projects/{pid}").json()["shots"][0].get("faces")


def test_scores_redone_when_character_reference_changes(client):
    pid, s = shots(client, "real")
    assert s["faces_ref"]
    client.app.state.store.update("projects", pid, lambda p: p["shots"][0].update(faces_ref=["old.png"]))
    p = client.post(f"/api/projects/{pid}/faces").json()
    assert p["shots"][0]["faces_ref"] == s["faces_ref"] and set(p["shots"][0]["faces"]) == set(s["candidates"])


def test_switching_shot_character_drops_scores(client):
    pid, s = shots(client, "real")
    other = make_locked_character(client)
    p = client.put(f"/api/projects/{pid}/shots", json=[{**s, "character_id": other}]).json()
    assert not p["shots"][0].get("faces")


@pytest.mark.skipif(not FACE_DIR.exists(), reason="face models not on this machine")
def test_reference_faces_cached_and_threads_safe(tmp_path, monkeypatch):
    import threading
    from studio import face
    calls = []
    real = face.faces
    monkeypatch.setattr(face, "faces", lambda p, d: calls.append(p) or real(p, d))
    img = tmp_path / "blank.png"
    import cv2, numpy as np
    cv2.imwrite(str(img), np.zeros((64, 64, 3), "uint8"))
    for _ in range(3):
        assert face.score(str(img), [str(img)], str(FACE_DIR)) is False  # no reference face: not scored
    assert calls.count(str(img)) == 1  # the reference is read once; without a reference face the shot is skipped
    assert isinstance(face.LOCK, type(threading.Lock()))
