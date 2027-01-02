"""Tests of how the wizard uses what wakes a server.

What it does is tested in internal/mac/wake.
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import get_args

import pytest
from lib import wake_service
from lib.config_files import ConfigFiles
from lib.go_programs import ROOT
from lib.mac_program import MacProgramError
from lib.wake_service import SHORTCUT, Missing

CODE = ROOT / "internal/mac/wake"


@pytest.mark.parametrize(
    "use",
    [
        wake_service.missing_on_mac,
        wake_service.missing_on_phone,
        wake_service.missing_call,
        wake_service.apply,
        wake_service.watch,
        wake_service.prepare_phone,
        wake_service.remains,
        wake_service.remove,
    ],
)
def test_the_program_knows_each_command(
    tmp_path: Path, use: Callable[[ConfigFiles], object]
) -> None:
    """It reads the config first, so without one it gets no further. With a command that it
    doesn't know, it would show its help instead."""
    with pytest.raises(MacProgramError, match=r"^open .*no such file or directory$"):
        use(ConfigFiles("dev1", tmp_path))


def test_both_languages_have_the_same_words() -> None:
    there = re.findall(r'\bMissing = "(.+)"$', (CODE / "look.go").read_text(), re.M)
    assert sorted(there) == sorted(get_args(Missing.__value__))
    assert f'shortcutName = "{SHORTCUT}"' in (CODE / "shortcut.go").read_text()
