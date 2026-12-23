"""Where projects are when nobody names a folder. No test touches the real user folder."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ves import service
from ves.contracts import CreateProject
from ves.service import ProjectService, default_folder, folder_note, user_folder

REPO = Path(__file__).parents[1]
FORMER = Path("Build/projects")


@pytest.fixture
def user(tmp_path, monkeypatch):
    """An empty working folder, and a made-up user folder in this process."""
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.delenv("VES_DATA_DIR", raising=False)
    folder = tmp_path / "user" / "studio.ves.desktop" / "projects"
    monkeypatch.setattr(service, "user_folder", lambda: folder)
    return folder


def add_project(folder, name="Mine"):
    ProjectService(folder).create_project(CreateProject(name=name, creation_key=name))


def test_the_folder_is_the_one_of_the_desktop_window():
    shell = REPO / "apps/desktop/src-tauri"
    identifier = json.loads((shell / "tauri.conf.json").read_text("utf-8"))["identifier"]
    assert user_folder().parts[-2:] == (identifier, "projects")
    source = (shell / "src/main.rs").read_text("utf-8")
    assert 'app.path().app_data_dir()?.join("projects")' in source
    assert REPO not in user_folder().parents


@pytest.mark.skipif(sys.platform != "win32", reason="Windows folder")
def test_windows_uses_the_roaming_folder():
    assert user_folder().parents[1] == Path(os.environ["APPDATA"])


@pytest.mark.skipif(sys.platform != "linux", reason="Linux folder")
def test_linux_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for value in ("", "relative"):
        monkeypatch.setenv("XDG_DATA_HOME", value)
        assert user_folder() == tmp_path / ".local/share/studio.ves.desktop/projects"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert user_folder() == tmp_path / "data/studio.ves.desktop/projects"


def test_a_new_person_gets_the_user_folder(user):
    FORMER.mkdir(parents=True)
    assert default_folder() == user and folder_note(user) is None
    ProjectService(FORMER)  # A store without projects means nothing either.
    assert default_folder() == user


def test_an_unreadable_store_counts_as_projects(user):
    FORMER.mkdir(parents=True)
    (FORMER / "projects.sqlite").write_bytes(b"not a database" * 100)
    assert default_folder() == FORMER


def test_projects_in_the_former_folder_stay_in_use(user):
    add_project(FORMER)
    assert default_folder() == FORMER
    note = folder_note(FORMER)
    assert str(FORMER.resolve()) in note and str(user) in note and "restore" in note
    assert "rename that new folder" not in note and not user.exists()
    ProjectService(user)
    note = folder_note(FORMER)
    assert "rename that new folder" in note and "Other projects" not in note
    add_project(user)
    assert default_folder() == FORMER
    assert "Other projects are in" in folder_note(FORMER)


def test_a_named_folder_wins(user, monkeypatch, tmp_path):
    add_project(FORMER)
    monkeypatch.setenv("VES_DATA_DIR", str(tmp_path / "named"))
    assert default_folder() == tmp_path / "named"
    monkeypatch.setenv("VES_DATA_DIR", str(FORMER))
    assert folder_note(default_folder()) is None


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux lets a test move the user folder")
@pytest.mark.parametrize("empty_store", [False, True])
def test_the_way_from_the_former_folder(tmp_path, empty_store):
    """The steps of docs/runbooks/backup.md with the real command line."""
    env = {k: v for k, v in os.environ.items() if k != "VES_DATA_DIR"}
    env |= {"HOME": str(tmp_path / "home"), "XDG_DATA_HOME": ""}
    new = tmp_path / "home/.local/share/studio.ves.desktop/projects"
    add_project(tmp_path / FORMER)

    def ves(*args, cwd=tmp_path):
        command = [sys.executable, "-m", "ves.cli", *map(str, args)]
        done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout), done.stderr

    if empty_store:  # Looking from another folder makes a store in the new one.
        (tmp_path / "elsewhere").mkdir()
        assert ves("list-projects", cwd=tmp_path / "elsewhere")[0] == {"projects": []}
        assert (new / "projects.sqlite").exists()
    listed, said = ves("list-projects")
    assert [p["name"] for p in listed["projects"]] == ["Mine"]
    assert said.startswith("VES note: ") and str(tmp_path / FORMER) in said and str(new) in said
    assert ves("capabilities")[1] == ""
    ves("backup", tmp_path / "move.zip")
    assert ("rename that new folder" in said) == empty_store
    if empty_store:
        new.rename(new.with_name("empty"))
    ves("restore", tmp_path / "move.zip", new)
    (tmp_path / FORMER).rename(tmp_path / "old")
    assert ves("list-projects") == (listed, "")
    assert not (tmp_path / FORMER).exists()
