"""What the scripts in this folder share."""

import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ValidationError


class InfraError(Exception):
    """Something the person running the script has to act on."""


class ConfigError(InfraError):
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


def exit_code(run: Callable[[Sequence[str]], None]) -> int:
    try:
        run(sys.argv[1:])
    except InfraError as error:
        print(error, file=sys.stderr)
        return 1
    return 0
