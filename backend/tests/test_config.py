from pathlib import Path
from studio.config import load


def test_first_load_writes_defaults(tmp_path):
    p = tmp_path / "config.json"
    cfg = load(p)
    assert p.exists()
    assert cfg["port"] == 8790
    assert cfg["flux2_bin"].endswith("zimg-env/bin/mflux-generate-flux2-edit")
    assert cfg["ltx_bin"].endswith("ltx-2-mlx/.venv/bin/ltx-2-mlx")


def test_second_load_keeps_user_edits(tmp_path):
    p = tmp_path / "config.json"
    load(p)
    p.write_text(p.read_text().replace("8790", "9000"))
    assert load(p)["port"] == 9000


def test_missing_keys_filled_from_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"port": 9001}')
    cfg = load(p)
    assert cfg["port"] == 9001 and "zimage_model" in cfg


def test_flux3_is_the_default_edit_engine(tmp_path):
    cfg = load(tmp_path / "config.json")
    assert cfg["flux3_bin"].endswith("zimg-env/bin/mflux-generate-flux3-edit")
    assert cfg["flux3_model"].endswith("models-bakeoff/flux3-klein-q8")
    assert cfg["edit_engine"] == "flux3"
    assert cfg["flux3_float16"] is True  # M1: ~26% faster, same image (measured 2026-12-17)


def test_tilde_paths_from_example_are_expanded(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"ltx_model": "~/Downloads/x", "port": 8790}')
    from studio import config
    cfg = config.load(p)
    assert cfg["ltx_model"] == str(Path.home() / "Downloads" / "x") and cfg["port"] == 8790


def test_packaged_defaults_live_in_the_app_home(tmp_path):
    """Installed from the .dmg: every model, engine and story lives under the app's own folder, not ~/Downloads."""
    from studio import config
    d = config.defaults(home=tmp_path)
    paths = {k: v for k, v in d.items() if k.endswith(("_bin", "_model", "_python", "_models")) and k not in ("translate_model", "lms_bin") and v}  # LM Studio stays optional, used only if installed
    assert paths and all(v.startswith(str(tmp_path)) for v in paths.values()), paths
    assert d["data_dir"] == str(tmp_path / "data")
    assert d["edit_engine"] == "flux3"  # TUM's choice: best faces; FLUX.2 Klein 4B is the optional fast pack
    assert d["higgs_model"] == ""  # never offered in the installed app


def test_create_default_reads_config_from_the_app_home(tmp_path, monkeypatch):
    from studio import app as A, config
    monkeypatch.setattr(config, "OLD_DATA", [])  # never the real stories on this Mac
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path))
    A.create_default()
    import json
    assert json.loads((tmp_path / "config.json").read_text())["data_dir"] == str(tmp_path / "data")


def test_packaged_app_uses_its_own_ffmpeg(tmp_path, monkeypatch):
    from studio import config
    monkeypatch.setenv("STUDIO_FFMPEG", "/Applications/Story Studio.app/Contents/Resources/bin/ffmpeg")
    assert config.defaults(home=tmp_path)["ffmpeg"].endswith("Resources/bin/ffmpeg")
    monkeypatch.delenv("STUDIO_FFMPEG")
    assert config.defaults(home=tmp_path)["ffmpeg"] == "ffmpeg"


def test_packaged_app_uses_its_own_uv(tmp_path, monkeypatch):
    from studio import config
    monkeypatch.setenv("STUDIO_UV", "/Applications/Story Studio.app/Contents/Resources/bin/uv")
    assert config.defaults(home=tmp_path)["uv"].endswith("bin/uv")


def test_server_stops_when_the_app_that_started_it_is_gone():
    from studio import app as A
    calls, parents = [], iter([100, 100, 1])
    A.watch_parent(100, getppid=lambda: next(parents), stop=lambda: calls.append("stop"), sleep=lambda s: None)
    assert calls == ["stop"]
