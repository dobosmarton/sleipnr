"""Answers one connection from a project. It runs outside the project's account.

It can fetch and push, or ask for one of the wishes, for one of its own repositories.
Git does the first two. For a push, it asks push.py before it accepts anything.
"""

import json
import os
import sys
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import IO, Final, Never

from lib.json_shapes import as_object

from gatekeeper.messages import GateError, Wish, refusal, success
from gatekeeper.mirror import ALONE, CLEAN_UP_NOW, open_mirror
from gatekeeper.push import REPOSITORY, SETTINGS
from gatekeeper.settings import read_settings
from gatekeeper.wishes import carry_out

# The longest text that GitHub takes is 64K signs, and in JSON each can need 12 bytes.
MAX_REQUEST_BYTES: Final = 1024 * 1024
SERVICES: Final = {"git-upload-pack": "upload-pack", "git-receive-pack": "receive-pack"}
# Second locks: the rules refuse the same, and say why.
LOCKS: Final = (
    *("-c", "receive.denyDeletes=true"),
    *("-c", "receive.denyNonFastForwards=true"),
    *("-c", "receive.fsckObjects=true"),
    *("-c", "receive.maxInputSize=1g"),
)
HOOK: Final = """#!{python} -Es
import sys

sys.path[0] = {place!r}
from gatekeeper.push import main

raise SystemExit(main())
"""


def answer(settings_path: Path, requests: IO[bytes], answers: IO[bytes]) -> None:
    settings = read_settings(settings_path)
    request = as_object(json.loads(requests.readline(MAX_REQUEST_BYTES)))
    repository, wish = str(request.get("repository")), str(request.get("do"))
    settings.refuse_others(repository)
    if wish in SERVICES:
        mirror = open_mirror(settings, repository)
        mirror.refresh()
        hooks = _write_hook(settings.state / "hooks")
        for_the_hook = {SETTINGS: str(settings_path), REPOSITORY: repository}
        _become_git(SERVICES[wish], mirror.folder, hooks, for_the_hook)
    result = carry_out(Wish(wish), request, settings, repository)
    answers.write(success(result))


def _become_git(
    service: str, folder: Path, hooks: Path, for_the_hook: Mapping[str, str]
) -> Never:
    """From here on, Git itself talks to the project's Git."""
    options = (*CLEAN_UP_NOW, *LOCKS, "-c", f"core.hooksPath={hooks}")
    command = ["git", *options, service, str(folder)]
    os.execvpe("git", command, {**os.environ, **ALONE, **for_the_hook})


def _write_hook(hooks: Path) -> Path:
    """Git takes the name of the file as the moment to run it."""
    hooks.mkdir(parents=True, exist_ok=True)
    place = str(Path(__file__).resolve().parent.parent)
    draft = hooks / f"draft-{os.getpid()}"
    draft.write_text(HOOK.format(python=sys.executable, place=place))
    draft.chmod(0o700)
    draft.replace(hooks / "pre-receive")
    return hooks


def main() -> int:
    # Without a buffer, because what follows the first line is for Git.
    with (
        open(sys.stdin.fileno(), "rb", buffering=0, closefd=False) as requests,
        open(sys.stdout.fileno(), "wb", buffering=0, closefd=False) as answers,
    ):
        try:
            answer(Path(sys.argv[1]), requests, answers)
        except (GateError, OSError, ValueError) as problem:
            print(problem, file=sys.stderr)
            with suppress(ConnectionError):  # the project may have hung up already
                answers.write(refusal(str(problem)))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
