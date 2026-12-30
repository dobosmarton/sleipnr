"""Offline tests of what happens with wrong details. The right ones are tested elsewhere."""

from pathlib import Path

import pytest
from fakes import FakeApi, gate_settings
from gatekeeper.messages import Wish
from gatekeeper.wishes import carry_out
from lib.json_shapes import ShapeError


@pytest.mark.parametrize(
    ("wish", "details"),
    [
        (Wish.CONFIRM_PUSH, {"branch": "agent/fix", "commit": "abc"}),
        (Wish.CONFIRM_PUSH, {"branch": 1, "commit": "abc", "private_files": []}),
        (Wish.READ_PULL_REQUEST, {}),
        (Wish.READ_PULL_REQUEST, {"number": "7/merge"}),
        (Wish.READ_PULL_REQUEST, {"number": -7}),
        (Wish.READ_PULL_REQUEST, {"number": True}),
        (Wish.OPEN_PULL_REQUEST, {"branch": "agent/fix", "title": " ", "text": "a"}),
        (
            Wish.OPEN_PULL_REQUEST,
            {"branch": "agent/fix", "title": "a", "text": "a", "draft": "no"},
        ),
        (Wish.CHANGE_PULL_REQUEST, {"number": 7}),
        (Wish.CHANGE_PULL_REQUEST, {"number": 7, "state": "closed"}),
        (Wish.COMMENT_ON_PULL_REQUEST, {"number": 7, "text": ["a"]}),
    ],
)
def test_nothing_reaches_github(
    tmp_path: Path, api: FakeApi, wish: Wish, details: dict[str, object]
) -> None:
    settings = gate_settings(tmp_path, api.address)
    with pytest.raises(ShapeError):
        carry_out(wish, details, settings, "me/app")
    assert api.asked == []
    assert list(tmp_path.iterdir()) == []
