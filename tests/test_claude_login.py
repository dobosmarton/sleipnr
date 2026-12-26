"""Runs claude_login.sh on this Mac, with a program that only pretends to be Claude."""

import subprocess
from pathlib import Path

import pytest
from fakes import INFRA

GOOD = "sk-ant-oat01-Good_token-1"
FAKE_CLAUDE = f"""#!/bin/bash
[ "$1" != setup-token ] || {{ echo "Your token: {GOOD}"; exit 0; }}
[ -z "${{ANTHROPIC_API_KEY:-}}" ] || exit 2
[ "$CLAUDE_CODE_OAUTH_TOKEN" = "{GOOD}" ]
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    program = tmp_path / "bin/claude"
    program.parent.mkdir()
    program.write_text(FAKE_CLAUDE)
    program.chmod(0o700)
    (tmp_path / "work").mkdir()
    return tmp_path


def sign_in(home: Path, typed: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(INFRA / "scripts/claude_login.sh")],
        input=f"{typed}\n",
        capture_output=True,
        text=True,
        check=False,
        env={
            "HOME": str(home),
            "PATH": f"{home}/bin:/usr/bin:/bin",
            "ANTHROPIC_API_KEY": "must-not-be-used",
        },
    )


def saved(home: Path) -> Path:
    return home / ".config/sleipnr/claude.env"


@pytest.mark.parametrize("typed", [GOOD, f"  {GOOD[:9]} {GOOD[9:]} "])
def test_a_working_token_is_saved_for_this_account_only(home: Path, typed: str) -> None:
    done = sign_in(home, typed)
    assert done.returncode == 0, done.stderr
    assert saved(home).read_text() == f"export CLAUDE_CODE_OAUTH_TOKEN={GOOD}\n"
    assert saved(home).stat().st_mode & 0o777 == 0o600


def test_the_screen_is_cleared_after_the_token_was_shown(home: Path) -> None:
    after = sign_in(home, GOOD).stdout.split("\033[3J")[1]
    assert GOOD not in after


@pytest.mark.parametrize("typed", ["sk-ant-wrong", "", "$(touch hacked)", "sk-ant-a'b"])
def test_anything_else_is_not_saved(home: Path, typed: str) -> None:
    done = sign_in(home, typed)
    assert done.returncode == 1
    assert not saved(home).exists()
    assert "Nothing was saved" in done.stderr


def test_a_failed_try_keeps_the_token_that_works(home: Path) -> None:
    sign_in(home, GOOD)
    sign_in(home, "sk-ant-wrong")
    assert GOOD in saved(home).read_text()
