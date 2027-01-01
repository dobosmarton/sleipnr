"""Sleipnr runs projects in any language, so it brings none of their tools itself."""

import re
import sys
from typing import Final

from fakes import INFRA
from lib.server_program import sources

NEEDED_WITHOUT_ANY_PROJECT: Final = {"tailscale", "git", "rex", "claude-code"}
# In a script, and in Go.
INSTALL: Final = re.compile(r'apt-get install (.+)|aptGet\(.*"install", (.+)\)')
CODE_FOR_THE_SERVER: Final = [
    INFRA / "aws/server.yaml",
    *(INFRA / "scripts").glob("*.sh"),
    *(file for file in sources() if file.suffix == ".go"),
]
PYTHON_FOR_THE_SERVER: Final = [file for file in sources() if file.suffix == ".py"]
IMPORT: Final = re.compile(r"^(?:from|import) ([\w.]+)", re.MULTILINE)


def test_the_server_gets_only_what_sleipnr_needs() -> None:
    words = {
        word.strip('",')
        for code in CODE_FOR_THE_SERVER
        for packages in INSTALL.findall(code.read_text())
        for word in " ".join(packages).split()
    }
    installed = {word for word in words if not word.startswith("-")}
    assert installed == NEEDED_WITHOUT_ANY_PROJECT


def test_python_on_the_server_needs_nothing_but_python() -> None:
    assert {*(INFRA / "scripts").glob("*.py")} <= {*PYTHON_FOR_THE_SERVER}
    imported = {
        name
        for script in PYTHON_FOR_THE_SERVER
        for name in IMPORT.findall(script.read_text())
    }
    own = {f"{path.parent.name}.{path.stem}" for path in PYTHON_FOR_THE_SERVER}
    others = {name.partition(".")[0] for name in imported - own}
    assert others <= sys.stdlib_module_names
