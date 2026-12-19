"""First-run setup of the installed app: model packs, disk check, resumable downloads, the user's own HF token."""
import json
from pathlib import Path

import pytest

from studio import setup as S


def test_packs_base_is_required_and_needs_no_login():
    ids = [p["id"] for p in S.PACKS]
    assert ids[0] == "base" and set(ids) >= {"base", "flux3", "video", "voice"}
    base = S.pack("base")
    assert base["required"] and not any(m.get("gated") for m in base["models"])
    assert {m["id"] for m in base["models"]} >= {"zimage", "flux2", "face"}  # characters, shots, face scores
    assert all(m["licence"] and m["licence_url"].startswith("https://") for p in S.PACKS for m in p["models"])
    assert S.pack("flux3")["models"][0]["gated"] and not S.pack("flux3")["required"]
    assert not any("higgs" in m["id"] for p in S.PACKS for m in p["models"])


def test_status_marks_finished_models_and_reports_free_disk(tmp_path):
    (tmp_path / "models" / "face").mkdir(parents=True)
    (tmp_path / "models" / "face" / S.DONE).write_text("{}")
    st = S.status(tmp_path, disk=lambda p: (500 * 2**30, 100 * 2**30, 400 * 2**30), mem=32 * 2**30, arm=True)
    base = next(p for p in st["packs"] if p["id"] == "base")
    assert next(m for m in base["models"] if m["id"] == "face")["installed"]
    assert not base["installed"]  # Z-Image and FLUX.2 not there yet
    assert st["free_gb"] == 400 and st["ram_gb"] == 32 and st["apple_silicon"]
    assert st["ready"] is False


class FakeHub:
    """Hugging Face as the downloader sees it: a file list and files that can be fetched from a byte offset."""
    def __init__(self, files, gated=False):
        self.files, self.gated, self.calls = files, gated, []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        if self.gated and "Authorization" not in headers:
            return 401, {}, iter([])
        if "/api/models/" in url:
            body = json.dumps([{"type": "file", "path": k, "size": len(v)} for k, v in self.files.items()]).encode()
            return 200, {}, iter([body])
        name = url.split("/resolve/main/")[1] if "/resolve/main/" in url else url.rsplit("/", 1)[1]
        data = self.files[name]
        start = int(headers.get("Range", "bytes=0-")[6:-1] or 0)
        return (206 if start else 200), {}, iter([data[start:start + 3], data[start + 3:]])


def test_download_fetches_every_file_and_marks_done(tmp_path):
    hub = FakeHub({"a.json": b"{}", "sub/w.safetensors": b"0123456789"})
    seen = []
    S.download({"id": "m", "repo": "org/m"}, tmp_path, get=hub, progress=lambda done, total: seen.append((done, total)))
    assert (tmp_path / "sub" / "w.safetensors").read_bytes() == b"0123456789"
    assert (tmp_path / S.DONE).exists() and seen[-1] == (12, 12)


def test_download_resumes_a_part_file_and_skips_finished_ones(tmp_path):
    hub = FakeHub({"a.json": b"{}", "w.bin": b"0123456789"})
    (tmp_path / "a.json").write_bytes(b"{}")
    (tmp_path / "w.bin.part").write_bytes(b"01234")
    S.download({"id": "m", "repo": "org/m"}, tmp_path, get=hub)
    assert (tmp_path / "w.bin").read_bytes() == b"0123456789" and not (tmp_path / "w.bin.part").exists()
    fetched = [(u, h) for u, h in hub.calls if "/resolve/" in u]
    assert [u.rsplit("/", 1)[1] for u, _ in fetched] == ["w.bin"] and fetched[0][1]["Range"] == "bytes=5-"


def test_gated_model_asks_for_the_users_token_and_never_shows_it(tmp_path):
    hub = FakeHub({"w.bin": b"x"}, gated=True)
    with pytest.raises(S.NeedsLogin) as e:
        S.download({"id": "flux3", "repo": "bfl/flux", "gated": True}, tmp_path, get=hub)
    assert "huggingface.co/bfl/flux" in str(e.value)
    S.download({"id": "flux3", "repo": "bfl/flux", "gated": True}, tmp_path, get=hub, token="hf_SECRET123")
    assert hub.calls[-1][1]["Authorization"] == "Bearer hf_SECRET123"
    assert "hf_SECRET123" not in json.dumps(S.status(tmp_path, disk=lambda p: (1, 1, 1), mem=1, arm=True))


def test_direct_file_models(tmp_path):
    hub = FakeHub({"face_detection_yunet_2023mar.onnx": b"onnx"})
    m = {"id": "face", "urls": ["https://huggingface.co/x/y/resolve/main/face_detection_yunet_2023mar.onnx"]}
    S.download(m, tmp_path, get=hub)
    assert (tmp_path / "face_detection_yunet_2023mar.onnx").read_bytes() == b"onnx" and (tmp_path / S.DONE).exists()


def test_token_is_kept_in_the_keychain_not_in_files(tmp_path):
    calls = []
    run = lambda argv, **kw: calls.append((argv, kw.get("input"))) or type("R", (), {"returncode": 0, "stdout": "hf_ABC\n"})()
    S.save_token("hf_ABC", run=run)
    argv, stdin = calls[0]
    assert argv == ["security", "-i"] and "add-generic-password" in stdin and "hf_ABC" in stdin  # never in argv
    with pytest.raises(ValueError):
        S.save_token('x" ; delete-keychain', run=run)
    assert S.load_token(run=run) == "hf_ABC"
    assert not any("hf_ABC" in f.read_text(errors="ignore") for f in tmp_path.rglob("*") if f.is_file())


# --- the setup API of the installed app ---------------------------------------------------------------------------
import time  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from studio.app import create_app  # noqa: E402


def hub_for_all():
    files = {"model.safetensors": b"w" * 10, "face_detection_yunet_2023mar.onnx": b"y", "face_recognition_sface_2021dec.onnx": b"s"}
    return FakeHub(files)


@pytest.fixture
def setup_client(tmp_path):
    tokens = {}
    hub = hub_for_all()
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(tmp_path)}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub, tokens=(lambda t: tokens.update(t=t), lambda: tokens.get("t")))
    with TestClient(app) as c:
        c.hub, c.tokens = hub, tokens
        yield c


def wait_idle(c):
    for _ in range(100):
        s = c.get("/api/setup").json()
        if not s["installing"]:
            return s
        time.sleep(0.02)
    raise AssertionError("setup still running")


def test_setup_status_in_the_installed_app(setup_client):
    s = setup_client.get("/api/setup").json()
    assert s["packaged"] and not s["ready"] and [p["id"] for p in s["packs"]][0] == "base"


def test_install_needs_the_licences_accepted_first(setup_client):
    r = setup_client.post("/api/setup/install", json={"pack": "base", "accept": ["zimage"]})
    assert r.status_code == 400 and "เงื่อนไข" in r.json()["detail"]


def test_install_a_pack_downloads_its_models(setup_client, tmp_path):
    ids = [m["id"] for m in S.pack("base")["models"]]
    assert setup_client.post("/api/setup/install", json={"pack": "base", "accept": ids}).status_code == 200
    s = wait_idle(setup_client)
    assert s["ready"] and all(m["installed"] for m in s["packs"][0]["models"])
    assert (tmp_path / "models" / "face" / "face_detection_yunet_2023mar.onnx").exists()


def test_gated_pack_without_a_token_says_how_to_sign_in(setup_client):
    setup_client.hub.gated = True
    setup_client.post("/api/setup/install", json={"pack": "flux3", "accept": ["flux3"]})
    s = wait_idle(setup_client)
    assert "huggingface.co/black-forest-labs/flux-3-image-klein" in s["error"] and s["need_login"]


def test_token_goes_to_the_keychain_and_is_never_returned(setup_client):
    assert setup_client.post("/api/setup/token", json={"token": "hf_SECRET9"}).status_code == 200
    assert setup_client.tokens["t"] == "hf_SECRET9"
    s = setup_client.get("/api/setup").json()
    assert s["has_token"] and "hf_SECRET9" not in json.dumps(s)


def test_source_checkout_has_no_setup(tmp_path):
    app = create_app({"data_dir": str(tmp_path / "data")}, argv_for=lambda j: ["/usr/bin/true"])
    with TestClient(app) as c:
        assert c.get("/api/setup").json() == {"packaged": False, "ready": True}
