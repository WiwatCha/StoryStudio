"""One server per stories folder, and the installed app picks up the stories made before it."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from studio import config, datalock


def test_second_server_on_the_same_data_is_refused(tmp_path):
    held = datalock.acquire(tmp_path)
    code = ("import sys; sys.path.insert(0, %r); from studio import datalock\n"
            "try:\n    datalock.acquire(%r)\nexcept datalock.Busy as e:\n    print('busy', e.pid); sys.exit(3)\n"
            % (str(Path(__file__).parents[1]), str(tmp_path)))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 3 and r.stdout.split() == ["busy", str(os.getpid())]
    held.close()  # the first one quit: the folder is free again
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0


def test_busy_message_is_thai_and_names_the_way_out():
    m = datalock.busy_message(1234)
    assert "Story Studio" in m and "ปิด" in m and "1234" in m


def stories(root: Path) -> Path:
    (root / "projects" / "p1").mkdir(parents=True)
    (root / "projects" / "p1" / "project.json").write_text('{"id": "p1", "name": "เรื่องเดิม"}')
    return root


def test_installed_app_uses_the_old_stories_after_a_backup(tmp_path):
    old = stories(tmp_path / "StoryStudio-App" / "studio_data")
    home = tmp_path / "home"
    home.mkdir()
    cfg = config.adopt_old_data(home, [old], now="20261219-0950")
    assert cfg["data_dir"] == str(old)
    backup = Path(cfg["data_backup"])
    assert backup.name == "studio_data-backup-20261219-0950" and (backup / "projects" / "p1" / "project.json").exists()
    assert json.loads((home / "config.json").read_text())["data_dir"] == str(old)
    # once chosen it stays: no second backup on the next start
    assert config.adopt_old_data(home, [old], now="20261220-0000")["data_backup"] == str(backup)
    assert not (backup.parent / "studio_data-backup-20261220-0000").exists()


def test_no_old_stories_means_the_app_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert config.adopt_old_data(home, [tmp_path / "nowhere"], now="x").get("data_dir") is None


def test_a_data_folder_the_user_set_is_left_alone(tmp_path):
    old = stories(tmp_path / "studio_data")
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps({"data_dir": str(tmp_path / "mine")}))
    assert config.adopt_old_data(home, [old], now="x")["data_dir"] == str(tmp_path / "mine")
    assert not list(tmp_path.glob("studio_data-backup-*"))


def test_create_default_holds_the_lock_and_refuses_a_busy_folder(tmp_path, monkeypatch, capsys):
    from studio import app as A
    monkeypatch.setattr(config, "OLD_DATA", [])
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path / "home"))
    A.create_default()  # holds the lock on home/data
    with pytest.raises(SystemExit) as e:
        A.create_default()
    assert e.value.code == 3 and "ปิดตัวนั้นก่อน" in capsys.readouterr().out


def test_create_default_takes_the_old_stories(tmp_path, monkeypatch):
    from studio import app as A
    old = stories(tmp_path / "studio_data")
    monkeypatch.setattr(config, "OLD_DATA", [old])
    monkeypatch.setenv("STUDIO_HOME", str(tmp_path / "home"))
    app = A.create_default()
    assert json.loads((tmp_path / "home" / "config.json").read_text())["data_dir"] == str(old)
    assert list(tmp_path.glob("studio_data-backup-*"))
