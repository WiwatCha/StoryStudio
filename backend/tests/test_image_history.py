"""Image history: every image a shot ever got stays, with the time it arrived, so older rounds can be picked again."""
from test_face_score import client, shots  # noqa: F401  (fixture and helper)
from test_api import idle


def test_each_new_image_records_when_it_arrived(client):
    pid, s = shots(client, "real")
    assert set(s["cand_at"]) == set(s["candidates"]) and all(t > 0 for t in s["cand_at"].values())


def test_reroll_keeps_older_images_and_their_times(client):
    pid, s = shots(client, "real")
    client.post(f"/api/projects/{pid}/shots/{s['id']}/reroll", json={"count": 2})
    idle(client)
    s2 = client.get(f"/api/projects/{pid}").json()["shots"][0]
    assert s2["candidates"][:3] == s["candidates"] and len(s2["candidates"]) == 5
    assert all(s2["cand_at"][c] == s["cand_at"][c] for c in s["candidates"])
    assert min(s2["cand_at"][c] for c in s2["candidates"][3:]) >= max(s["cand_at"].values())
    # an old image can still be picked
    assert client.put(f"/api/projects/{pid}/shots/{s['id']}/pick", json={"path": s["candidates"][0]}).status_code == 200


def test_editing_shot_text_keeps_image_times(client):
    pid, s = shots(client, "real")
    client.put(f"/api/projects/{pid}/shots", json=[{**s, "description": "หัวเราะ"}])
    assert client.get(f"/api/projects/{pid}").json()["shots"][0]["cand_at"] == s["cand_at"]
