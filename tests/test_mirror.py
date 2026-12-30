"""Offline tests of the gatekeeper's copy. The rest of it is tested in test_gatekeeper.py."""

from pathlib import Path

import pytest
from fakes import Answer, FakeApi
from gatekeeper.messages import GateError, KeyRefusedError
from gatekeeper.mirror import Mirror

QUESTION = ("GET", "/me/app.git/info/refs")


def copy_of(api: FakeApi, folder: Path) -> Mirror:
    """With a sign-in as a part of the address, because the real one is only for GitHub."""
    address = api.address.replace("://", "://me:made-up@")
    return Mirror(folder / "copy", f"{address}/me/app.git", {})


def test_a_key_that_expired_is_called_so(tmp_path: Path, api: FakeApi) -> None:
    api.answers[QUESTION] = Answer("", 401)
    with pytest.raises(KeyRefusedError, match="has to replace it"):
        copy_of(api, tmp_path).refresh()


def test_other_problems_keep_their_reason(tmp_path: Path, api: FakeApi) -> None:
    api.answers[QUESTION] = Answer("", 404)
    with pytest.raises(GateError, match="not found"):
        copy_of(api, tmp_path).refresh()
