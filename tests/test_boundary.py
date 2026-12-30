"""Sleipnr runs projects in any language, so it brings none of their tools itself."""

import re
import shlex
import sys
from typing import Final

from fakes import DEV1, INFRA
from lib.servers import programs, setup_script

NEEDED_WITHOUT_ANY_PROJECT: Final = {"tailscale", "git", "rex", "claude-code"}
INSTALL: Final = re.compile(r"apt-get install (.+)")
SCRIPTS_FOR_THE_SERVER: Final = [
    INFRA / "aws/server.yaml",
    *sorted((INFRA / "scripts").glob("*.sh")),
]
PYTHON_FOR_THE_SERVER: Final = [
    *sorted((INFRA / "scripts").glob("*.py")),
    *(INFRA / name for name in programs() if "/" in name),
]
IMPORT: Final = re.compile(r"^(?:from|import) ([\w.]+)", re.MULTILINE)


def test_the_server_gets_only_what_sleipnr_needs() -> None:
    installed = {
        word
        for script in SCRIPTS_FOR_THE_SERVER
        for packages in INSTALL.findall(script.read_text())
        for word in packages.split()
        if not word.startswith("-")
    }
    assert installed == NEEDED_WITHOUT_ANY_PROJECT


def test_python_on_the_server_needs_nothing_but_python() -> None:
    imported = {
        name
        for script in PYTHON_FOR_THE_SERVER
        for name in IMPORT.findall(script.read_text())
    }
    own = {f"{path.parent.name}.{path.stem}" for path in PYTHON_FOR_THE_SERVER}
    others = {name.partition(".")[0] for name in imported - own}
    assert others <= sys.stdlib_module_names


def test_setup_brings_all_of_that_python() -> None:
    script, _ = setup_script(DEV1)
    for part in PYTHON_FOR_THE_SERVER:
        assert shlex.quote(part.read_text()) in script
