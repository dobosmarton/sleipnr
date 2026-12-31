"""Offline tests of finding and writing the config files."""

from pathlib import Path

import pytest
from fakes import DEV1, config_with
from lib.common import ConfigError
from lib.config_files import ConfigFiles, known_servers


def test_what_is_saved_can_be_read_again_by_you_only(tmp_path: Path) -> None:
    files = ConfigFiles("dev1", tmp_path / "private")
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    assert files.server() == DEV1
    assert files.tailnet() == config_with(1)
    for path in (files.server_path, files.tailnet_path):
        assert path.stat().st_mode & 0o777 == 0o600


def test_a_server_without_an_image_is_valid(tmp_path: Path) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1.model_copy(update={"image": None}))
    assert files.server().image is None


@pytest.mark.parametrize("word", ["", "  ", "--"])
def test_a_banned_word_that_every_message_has_is_refused(
    tmp_path: Path, word: str
) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1.model_copy(update={"banned_words": {"p1": [word]}}))
    with pytest.raises(ConfigError, match=r"banned_words\.p1\.0"):
        files.server()


def test_only_servers_are_found(tmp_path: Path) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    (tmp_path / "notes.md").write_text("instance_type")
    assert known_servers(tmp_path) == ["dev1"]
