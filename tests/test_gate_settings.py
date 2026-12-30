"""Offline tests of what the gatekeeper of a project knows."""

import json
from pathlib import Path

import pytest
from gatekeeper.messages import GateError
from gatekeeper.settings import Settings, read_settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "keys").mkdir()
    places = {name: str(tmp_path / name) for name in ("state", "keys", "work")}
    lists = {name: str(tmp_path / name) for name in ("shared_list", "repositories")}
    (tmp_path / "repositories").write_text('{"me/app": "app", "me/new": "new"}')
    file = tmp_path / "settings.json"
    file.write_text(json.dumps({**places, **lists, "github": "", "api": ""}))
    return read_settings(file)


def test_each_repository_has_its_own_key(settings: Settings) -> None:
    (settings.keys / "me@app").write_text("made-up\n")
    assert settings.key_of("me/app") == "made-up"
    assert settings.key_of("me/new") is None


def test_an_empty_file_is_no_key(settings: Settings) -> None:
    (settings.keys / "me@app").write_text("\n")
    assert settings.key_of("me/app") is None


@pytest.mark.parametrize("key", [b"made-up\nmade-up", b"made up", b"made-up\xff"])
def test_a_damaged_key_is_refused_without_showing_it(
    settings: Settings, key: bytes
) -> None:
    (settings.keys / "me@app").write_bytes(key)
    with pytest.raises(GateError) as found:
        settings.key_of("me/app")
    assert str(found.value).startswith("The key for me/app is damaged.")


@pytest.mark.usefixtures("settings")
def test_a_project_can_have_no_repository(tmp_path: Path) -> None:
    (tmp_path / "repositories").unlink()
    with pytest.raises(GateError, match="It has: none"):
        read_settings(tmp_path / "settings.json").refuse_others("me/app")


@pytest.mark.parametrize("name", ["me/other", "me/app.git", "", "../me/app"])
def test_only_the_repositories_of_the_project(settings: Settings, name: str) -> None:
    settings.refuse_others("me/app")
    with pytest.raises(GateError, match="doesn't use"):
        settings.refuse_others(name)
