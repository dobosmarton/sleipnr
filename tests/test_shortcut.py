"""Offline tests of the iPhone shortcut."""

import plistlib
from collections import Counter

from lib import shortcut
from lib.phone_list import FILE_NAME


def ids_in(value: object, key: str) -> list[str]:
    """Every value of this key, at any depth."""
    if isinstance(value, dict):
        own = [str(value[key])] if key in value else []
        return own + [found for part in value.values() for found in ids_in(part, key)]
    if isinstance(value, list):
        return [found for part in value for found in ids_in(part, key)]
    return []


def test_every_action_uses_only_results_from_before() -> None:
    known: set[str] = set()
    for action in shortcut.actions():
        assert set(ids_in(action, "OutputUUID")) <= known
        known |= set(ids_in(action, "UUID"))


def test_every_block_is_closed() -> None:
    groups = Counter(
        group
        for action in shortcut.actions()
        for group in ids_in(action, "GroupingIdentifier")
    )
    assert set(groups.values()) == {2}


def test_it_holds_no_address() -> None:
    """Apple gets a copy when it signs the shortcut."""
    text = plistlib.dumps(plistlib.loads(shortcut.build())).decode()
    content = text.split("<plist", 1)[1]
    assert "http" not in content
    assert FILE_NAME in content
