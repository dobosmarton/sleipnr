"""Whether everyone can read a repository. That can change at any time, so ask each time."""

import json
from typing import Final
from urllib.request import Request, urlopen

from lib.json_shapes import as_object

from gatekeeper.settings import Settings

TIMEOUT_SECONDS: Final = 10


def is_public(settings: Settings, repository: str) -> bool:
    """Also yes if GitHub doesn't say, because then you get asked."""
    request = Request(f"{settings.api}/repos/{repository}")
    if key := settings.key_of(repository):
        # The key doesn't follow if GitHub sends us to another address.
        request.add_unredirected_header("Authorization", f"Bearer {key}")
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
            facts = as_object(json.load(answer))
    except (OSError, ValueError):
        return True
    return facts.get("private") is not True
