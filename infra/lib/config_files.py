"""What this Mac keeps about one server, in the folder that git ignores."""

from dataclasses import dataclass
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel

from lib.common import INFRA, read_config, write_private
from lib.server_config import Server
from lib.tailnet_config import Config

PRIVATE: Final = INFRA.parent / "private"
TAILNET_ENDING: Final = ".tailnet.json"


@dataclass(frozen=True, slots=True)
class ConfigFiles:
    name: str
    folder: Path = PRIVATE

    @classmethod
    def of(cls, server_path: Path) -> Self:
        return cls(server_path.stem, server_path.parent)

    @property
    def server_path(self) -> Path:
        return self.folder / f"{self.name}.json"

    @property
    def tailnet_path(self) -> Path:
        return self.folder / f"{self.name}{TAILNET_ENDING}"

    @property
    def shared_folder(self) -> Path:
        """What internal/mac/memory keeps: the last sync, and old versions of your files."""
        return self.folder / "shared" / self.name

    def server(self) -> Server:
        return read_config(Server, self.server_path)

    def tailnet(self) -> Config:
        return read_config(Config, self.tailnet_path)

    def save_server(self, server: Server) -> None:
        write_private(self.server_path, _as_json(server))

    def save_tailnet(self, config: Config) -> None:
        write_private(self.tailnet_path, _as_json(config))


def _as_json(config: BaseModel) -> str:
    return config.model_dump_json(indent=2, exclude_none=True) + "\n"


def known_servers(folder: Path = PRIVATE) -> list[str]:
    return sorted(path.stem for path in folder.glob("*.json") if _is_server(path))


def _is_server(path: Path) -> bool:
    """The folder also holds other files, such as the ones about the tailnet."""
    return '"instance_type"' in path.read_text()
