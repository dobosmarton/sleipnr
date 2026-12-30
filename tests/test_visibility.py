"""Offline tests of the question whether everyone can read a repository."""

from pathlib import Path

import pytest
from fakes import Answer, FakeApi, open_api
from gatekeeper.messages import KeyRefusedError
from gatekeeper.visibility import is_public


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"private": True}, False),
        ({"private": False}, True),
        ({"private": "true"}, True),
        ({}, True),
        ([], True),
        (Answer("not JSON"), True),
        (Answer({}, 404), True),
    ],
)
def test_only_a_clear_answer_makes_it_private(
    tmp_path: Path, api: FakeApi, facts: object, expected: bool
) -> None:
    api.answers["GET", "/repos/me/app"] = facts
    assert is_public(open_api(tmp_path, api.address)) is expected


def test_a_key_that_expired_asks_you_nothing(tmp_path: Path, api: FakeApi) -> None:
    api.answers["GET", "/repos/me/app"] = Answer({"message": "Bad credentials"}, 401)
    with pytest.raises(KeyRefusedError):
        is_public(open_api(tmp_path, api.address))
