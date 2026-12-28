"""Keep the shared files of a project the same on this Mac and on the server.

  uv run infra/files.py once  private/dev1.json p1   sync now, and say what is the same
  uv run infra/files.py watch private/dev1.json p1   go on until Ctrl-C; macOS runs this in the background

To choose which files are shared, run ./sleipnr files.
The full guide is in infra/README.md.
"""

from collections.abc import Sequence
from pathlib import Path

from lib.common import ConfigError, exit_code
from lib.comparison import describe
from lib.config_files import ConfigFiles
from lib.project_sync import sync_now
from lib.sync_agent import keep_in_sync


def sync_once(files: ConfigFiles, project: str) -> None:
    for folder, result in sync_now(files, project, print).items():
        print(f"{folder}: {describe(result)}")


def run(arguments: Sequence[str]) -> None:
    match arguments:
        case ["once", path, project]:
            sync_once(ConfigFiles.of(Path(path)), project)
        case ["watch", path, project]:
            keep_in_sync(ConfigFiles.of(Path(path)), project)
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
