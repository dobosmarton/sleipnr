"""What the commands and the other files in this folder share."""

import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Final

from pydantic import BaseModel, Field, ValidationError

from lib.progress import working

INFRA: Final = Path(__file__).parent.parent
FOR_AWS: Final = INFRA / "aws"
FOR_SERVER: Final = INFRA / "scripts"
LOOK_EVERY_SECONDS: Final = 5

# Neutral names only: device names can end up in public certificate logs.
type ProjectName = Annotated[str, Field(pattern=r"^p[1-9][0-9]*$")]


def file_account(project: str) -> str:
    """The account of a project that can only exchange shared files."""
    return f"{project}-files"


class InfraError(Exception):
    """Something the person running the script has to act on."""


class ConfigError(InfraError):
    pass


class WaitError(InfraError):
    pass


def read_config[T: BaseModel](model: type[T], path: Path) -> T:
    try:
        return model.model_validate_json(path.read_bytes())
    except OSError as error:
        raise ConfigError(f"Cannot read {path}: {error.strerror}") from error
    except ValidationError as error:
        problems = [
            f"  {'.'.join(map(str, problem['loc'])) or 'file'}: {problem['msg']}"
            for problem in error.errors()
        ]
        raise ConfigError("\n".join([f"{path} is not valid:", *problems])) from error


def write_private(path: Path, text: str) -> None:
    """Replace the file in one step. Only your own account can read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.new")
    draft.touch(mode=0o600)
    draft.write_text(text)
    draft.replace(path)


def parse[T: BaseModel](model: type[T], text: str) -> T:
    try:
        return model.model_validate_json(text)
    except ValidationError:
        # The answer may hold a sign-in link, so it must not reach the message.
        raise InfraError(f"Got an answer that is not a {model.__name__}.") from None


def wait_for[T](what: str, look: Callable[[], T | None], minutes: float = 15) -> T:
    deadline = time.monotonic() + minutes * 60
    with working(f"Waiting for {what}"):
        while time.monotonic() < deadline:
            found = look()
            if found is not None:
                return found
            time.sleep(LOOK_EVERY_SECONDS)
    raise WaitError(
        f"Gave up after {minutes} minutes waiting for {what}. "
        "Run the same command again to continue."
    )


def wait_until(what: str, is_so: Callable[[], bool], minutes: float = 15) -> None:
    wait_for(what, lambda: is_so() or None, minutes)


def exit_code(run: Callable[[Sequence[str]], None]) -> int:
    try:
        run(sys.argv[1:])
    except InfraError as error:
        print(error, file=sys.stderr)
        return 1
    return 0
