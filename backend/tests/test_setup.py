"""First-run setup of the installed app: model packs, disk check, resumable downloads, the user's own HF token."""
import json
from pathlib import Path

import pytest

from studio import setup as S


def test_packs_base_is_required_and_uses_flux3():
    ids = [p["id"] for p in S.PACKS]
    assert ids[0] == "base" and set(ids) >= {"base", "fast", "video", "voice"}
    base = S.pack("base")
    assert base["required"] and {m["id"] for m in base["models"]} >= {"zimage", "flux3", "face"}  # characters, shots, faces
    assert next(m for m in base["models"] if m["id"] == "flux3")["gated"]  # the user's own HF login
    assert not any(m.get("gated") for m in S.pack("fast")["models"])
    assert all(m["licence"] and m["licence_url"].startswith("https://") for p in S.PACKS for m in p["models"])
    assert not any("higgs" in m["id"] for p in S.PACKS for m in p["models"])


def test_status_marks_finished_models_and_reports_free_disk(tmp_path):
    (tmp_path / "models" / "face").mkdir(parents=True)
    (tmp_path / "models" / "face" / S.DONE).write_text("{}")
    st = S.status(tmp_path, disk=lambda p: (500 * 2**30, 100 * 2**30, 400 * 2**30), mem=32 * 2**30, arm=True)
    base = next(p for p in st["packs"] if p["id"] == "base")
    assert next(m for m in base["models"] if m["id"] == "face")["installed"]
    assert not base["installed"]  # Z-Image and FLUX 3 not there yet
    assert st["free_gb"] == 400 and st["ram_gb"] == 32 and st["apple_silicon"]
    assert st["ready"] is False


class FakeHub:
    """Hugging Face as the downloader sees it: a file list and files that can be fetched from a byte offset."""
    def __init__(self, files, gated=False):
        self.files, self.gated, self.calls = files, gated, []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        if self.gated and self.gated in url and "Authorization" not in headers:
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
    hub = FakeHub({"w.bin": b"x"}, gated="bfl/flux")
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


def fake_run(argv, **kw):
    """uv as the tests see it: `venv` leaves an env with the tested version of the runtime's package."""
    if argv[1] == "venv":
        env = Path(argv[-1])
        for e in S.ENGINES.values():
            if env.name == next(k for k, v in S.ENGINES.items() if v is e):
                fake_env(env, e["pkg"], e["version"])
    return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()


@pytest.fixture
def setup_client(tmp_path):
    tokens = {}
    hub = hub_for_all()
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(tmp_path)}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub, tokens=(lambda t: tokens.update(t=t), lambda: tokens.get("t")), setup_places={},
                     setup_run=fake_run)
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
    setup_client.tokens["t"] = "hf_X"  # FLUX 3 is gated
    ids = [m["id"] for m in S.pack("base")["models"]]
    assert setup_client.post("/api/setup/install", json={"pack": "base", "accept": ids}).status_code == 200
    s = wait_idle(setup_client)
    assert s["ready"] and all(m["installed"] for m in s["packs"][0]["models"])
    assert (tmp_path / "models" / "face" / "face_detection_yunet_2023mar.onnx").exists()


def test_gated_pack_without_a_token_says_how_to_sign_in(setup_client):
    setup_client.hub.gated = "flux-3-image-klein"
    setup_client.post("/api/setup/install", json={"pack": "base", "accept": ["zimage", "flux3", "face"]})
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


# --- models already on this Mac are used where they are, never copied or downloaded again -----------------------
def fake_model(path: Path, files: dict[str, int]):
    for name, size in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "wb") as h:
            h.truncate(size)  # sparse: takes no real disk
    return path


GB = 2**30


def test_verify_checks_the_files_and_the_size(tmp_path):
    ok = fake_model(tmp_path / "flux3", {"mflux_model.json": 0, "transformer/0.safetensors": 9 * GB})
    (ok / "mflux_model.json").write_text('{"upstream": {"repo_id": "black-forest-labs/flux-3-image-klein"}}')
    assert S.verify("flux3", ok) == (True, "")
    wrong = fake_model(tmp_path / "other", {"mflux_model.json": 0, "transformer/0.safetensors": 9 * GB})
    (wrong / "mflux_model.json").write_text('{"repo_id": "black-forest-labs/FLUX.2-klein-4B"}')
    assert S.verify("flux3", wrong)[0] is False  # a different model
    small = fake_model(tmp_path / "ltx", {"config.json": 1, "connector.safetensors": 1, "transformer-distilled.safetensors": GB,
                                          "vae_decoder.safetensors": 1})
    ok2, why = S.verify("ltx", small)
    assert not ok2 and "GB" in why  # half-downloaded


def test_found_models_are_linked_in_place(tmp_path):
    dev = fake_model(tmp_path / "Downloads" / "models-tts" / "VoxCPM2-8bit", {"config.json": 1, "model.safetensors": 3 * GB})
    home = tmp_path / "home"
    found = S.find(home, places={"voxcpm": [dev, tmp_path / "nowhere"]})
    assert found == {"voxcpm": str(dev)}
    S.adopt(home, "voxcpm", dev)
    link = S.model_dir(home, "voxcpm")
    assert link.is_symlink() and link.resolve() == dev.resolve()
    assert not (dev / S.DONE).exists()  # nothing written into the user's own model folder
    st = S.status(home, disk=lambda p: (1, 1, 1), mem=1, arm=True)
    m = next(m for p in st["packs"] for m in p["models"] if m["id"] == "voxcpm")
    assert m["installed"] and m["in_place"] == str(dev)


def test_adopt_refuses_a_folder_that_fails_the_check(tmp_path):
    bad = fake_model(tmp_path / "w", {"config.json": 1})
    with pytest.raises(ValueError):
        S.adopt(tmp_path / "home", "whisper", bad)


def test_hugging_face_cache_counts_as_found(tmp_path):
    snap = fake_model(tmp_path / "hub" / "models--mlx-community--whisper-large-v3-turbo" / "snapshots" / "abc",
                      {"config.json": 1, "weights.safetensors": 2 * GB})
    places = S.default_places(cache=tmp_path / "hub", dev={})
    assert snap in places["whisper"]


def test_setup_api_lists_found_models_and_uses_them(tmp_path):
    dev = fake_model(tmp_path / "Downloads" / "whisper", {"config.json": 1, "weights.safetensors": 2 * GB})
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(tmp_path / "home")}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub_for_all(), tokens=(lambda t: None, lambda: None), setup_places={"whisper": [dev]},
                     setup_run=fake_run)
    with TestClient(app) as c:
        m = next(m for p in c.get("/api/setup").json()["packs"] for m in p["models"] if m["id"] == "whisper")
        assert m["found"] == str(dev) and not m["installed"]
        assert c.post("/api/setup/use", json={"model": "whisper"}).status_code == 200
        m = next(m for p in c.get("/api/setup").json()["packs"] for m in p["models"] if m["id"] == "whisper")
        assert m["installed"] and m["in_place"] == str(dev)
        assert c.post("/api/setup/use", json={"model": "whisper", "path": str(tmp_path)}).status_code == 400


def test_install_skips_models_already_in_place(tmp_path):
    dev = fake_model(tmp_path / "zi", {"mflux_model.json": 0, "transformer/0.safetensors": 6 * GB})
    (dev / "mflux_model.json").write_text('{"repo_id": "Tongyi-MAI/Z-Image-Turbo"}')
    hub = hub_for_all()
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(tmp_path / "home")}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub, tokens=(lambda t: None, lambda: "hf_X"), setup_places={"zimage": [dev]}, setup_run=fake_run)
    with TestClient(app) as c:
        c.post("/api/setup/use", json={"model": "zimage"})
        c.post("/api/setup/install", json={"pack": "base", "accept": ["zimage", "flux3", "face"]})
        assert wait_idle(c)["ready"]
        assert not any("Z-Image" in u for u, _ in hub.calls)


# --- model runtimes (Python envs): used in place when the version matches, else made fresh with uv --------------
def fake_env(root: Path, pkg: str, ver: str, bins=()):
    (root / "lib" / "python3.12" / "site-packages" / f"{pkg}-{ver}.dist-info").mkdir(parents=True)
    (root / "bin").mkdir(parents=True, exist_ok=True)
    for b in ("python", *bins):
        (root / "bin" / b).write_text("")
    return root


def test_engine_in_place_only_with_the_tested_version(tmp_path):
    good = fake_env(tmp_path / "zimg-env", "mflux", "0.24.0", ["mflux-generate-flux3-edit"])
    old = fake_env(tmp_path / "old-env", "mflux", "0.21.0")
    assert S.engine_version(good, "mflux") == "0.24.0"
    home = tmp_path / "home"
    assert S.find_engines(home, {"image": [old, good]}) == {"image": str(good)}
    S.adopt_engine(home, "image", good)
    assert (home / "engines" / "image").resolve() == good.resolve()
    st = S.status(home, disk=lambda p: (1, 1, 1), mem=1, arm=True)
    assert next(e for e in st["engines"] if e["id"] == "image")["installed"]


def test_fresh_engine_is_made_with_uv_at_pinned_versions(tmp_path):
    cmds = S.engine_cmds("image", tmp_path / "engines" / "image", uv="/app/uv")
    assert cmds[0][:3] == ["/app/uv", "venv", "--python"] and cmds[0][3] == "3.12"
    assert any("mflux==0.24.0" in c for c in cmds[1])
    v = S.engine_cmds("video", tmp_path / "v", uv="uv")
    assert any("dgrauet/ltx-2-mlx" in a and "@fb838fb" in a for c in v for a in c)


def test_installing_a_pack_makes_its_engine_first(tmp_path):
    ran = []
    def run(argv, **kw):
        ran.append(argv)
        if argv[1] == "venv":  # what uv would leave behind
            fake_env(Path(argv[-1]), "mflux", "0.24.0")
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(tmp_path / "home")}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub_for_all(), tokens=(lambda t: None, lambda: "hf_X"), setup_places={}, setup_run=run)
    with TestClient(app) as c:
        c.post("/api/setup/install", json={"pack": "base", "accept": ["zimage", "flux3", "face"]})
        s = wait_idle(c)
        assert s["ready"] and ran and ran[0][1] == "venv"


def test_setup_says_where_the_stories_are(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"data_dir": "/x/studio_data", "data_backup": "/x/studio_data-backup-1"}))
    app = create_app({"data_dir": str(tmp_path / "data"), "home": str(home)}, argv_for=lambda j: ["/usr/bin/true"],
                     setup_get=hub_for_all(), tokens=(lambda t: None, lambda: None), setup_places={}, setup_run=fake_run)
    with TestClient(app) as c:
        s = c.get("/api/setup").json()
        assert s["data_dir"] == "/x/studio_data" and s["data_backup"] == "/x/studio_data-backup-1"
