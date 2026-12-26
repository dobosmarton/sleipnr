"""Offline tests of the list that iCloud brings to the iPhone."""

import json
from pathlib import Path

import pytest
from lib import phone_list
from lib.phone_list import PhoneListError
from lib.wake_service import Access

FIRST = Access(secret="one", address="https://one.example/")
SECOND = Access(secret="two", address="https://two.example/")


def test_a_new_server_joins_the_others(tmp_path: Path) -> None:
    phone_list.save("dev1", FIRST, tmp_path)
    phone_list.save("dev2", SECOND, tmp_path)
    assert phone_list.holds("dev1", FIRST, tmp_path)
    assert phone_list.holds("dev2", SECOND, tmp_path)


def test_a_new_secret_replaces_the_old_one(tmp_path: Path) -> None:
    phone_list.save("dev1", FIRST, tmp_path)
    phone_list.save("dev1", SECOND, tmp_path)
    assert not phone_list.holds("dev1", FIRST, tmp_path)
    assert len(phone_list.read(tmp_path).servers) == 1


def test_removing_a_server_keeps_the_others(tmp_path: Path) -> None:
    phone_list.save("dev1", FIRST, tmp_path)
    phone_list.save("dev2", SECOND, tmp_path)
    phone_list.remove("dev1", tmp_path)
    assert [server.name for server in phone_list.read(tmp_path).servers] == ["dev2"]


def test_only_you_can_read_it_and_the_shortcut_finds_its_fields(tmp_path: Path) -> None:
    phone_list.save("dev1", FIRST, tmp_path)
    path = tmp_path / phone_list.FILE_NAME
    assert path.stat().st_mode & 0o777 == 0o600
    (server,) = json.loads(path.read_text())["servers"]
    assert server == {"name": "dev1", "address": FIRST.address, "secret": "one"}


def test_without_icloud_it_says_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(PhoneListError, match="iCloud Drive"):
        phone_list.save("dev1", FIRST, tmp_path / "missing")
