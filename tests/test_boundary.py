"""Sleipnr runs projects in any language, so it brings none of their tools itself."""

import re
from typing import Final

from fakes import INFRA

NEEDED_WITHOUT_ANY_PROJECT: Final = {"tailscale", "git", "rex", "claude-code"}
INSTALL: Final = re.compile(r"apt-get install (.+)")
SCRIPTS_FOR_THE_SERVER: Final = [
    INFRA / "aws/server.yaml",
    *sorted((INFRA / "scripts").glob("*.sh")),
]


def test_the_server_gets_only_what_sleipnr_needs() -> None:
    installed = {
        word
        for script in SCRIPTS_FOR_THE_SERVER
        for packages in INSTALL.findall(script.read_text())
        for word in packages.split()
        if not word.startswith("-")
    }
    assert installed == NEEDED_WITHOUT_ANY_PROJECT
