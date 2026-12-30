"""Whether everyone can read a repository. That can change at any time, so ask each time."""

from lib.json_shapes import ShapeError

from gatekeeper.github_api import GitHubApi
from gatekeeper.messages import GateError, KeyRefusedError


def is_public(api: GitHubApi) -> bool:
    """Also yes if GitHub doesn't say, because then you get asked."""
    try:
        return api.get().get("private") is not True
    except KeyRefusedError:
        raise  # a push would fail anyway, so there is nothing to ask you about
    except (GateError, ShapeError):
        return True
