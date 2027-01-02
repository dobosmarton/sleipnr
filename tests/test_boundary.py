"""Sleipnr runs projects in any language, so it brings none of their tools itself."""

import re
from typing import Final

from fakes import INFRA
from lib.go_programs import SERVER_PROGRAM

NEEDED_WITHOUT_ANY_PROJECT: Final = {"tailscale", "git", "rex", "claude-code"}
# In a script, and in Go.
INSTALL: Final = re.compile(r'apt-get install (.+)|aptGet\(.*"install", (.+)\)')
CODE_FOR_THE_SERVER: Final = [
    INFRA / "aws/server.yaml",
    *(INFRA / "scripts").glob("*.sh"),
    *(file for file in SERVER_PROGRAM.sources() if file.suffix == ".go"),
]


def test_the_server_gets_only_what_sleipnr_needs() -> None:
    words = {
        word.strip('",')
        for code in CODE_FOR_THE_SERVER
        for packages in INSTALL.findall(code.read_text())
        for word in " ".join(packages).split()
    }
    installed = {word for word in words if not word.startswith("-")}
    assert installed == NEEDED_WITHOUT_ANY_PROJECT
