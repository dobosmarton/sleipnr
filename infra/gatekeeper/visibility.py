"""Whether everyone can read a repository. That can change at any time, so ask each time."""

from lib.json_shapes import ShapeError

from gatekeeper.github_api import GitHubApi
from gatekeeper.messages import GateError


def is_public(api: GitHubApi) -> bool:
    """Also yes if GitHub doesn't say, because then you get asked."""
    try:
        return api.get().get("private") is not True
    except (GateError, ShapeError):
        return True
