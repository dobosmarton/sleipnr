"""Exchanges the shared files of one project with the Mac of its owner.

It runs on the server as a service of the project's account, once per connection. Which
files are shared is in a list that only the admin can change, so whoever connects here can't
ask for more. Keys go one way: they can be written here, and never read.
"""

import getpass
import json
import re
import sys
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import IO, Final

from lib.frames import LATEST_TIME, FrameError, receive_contents, receive_line, send
from lib.shared_folder import (
    EVERYTHING,
    MAX_FILE_BYTES,
    File,
    Shared,
    SharedFolder,
    SharedFolderError,
    delete,
    read,
    write,
)

GREETING: Final = {"sleipnr": "shared files"}
LISTS: Final = Path("/etc/sleipnr/files")
NOT_LITERAL_IN_GIT: Final = re.compile(r"[\\*?\[ ]")


class RequestError(Exception):
    """The Mac asked for something that isn't shared, or in a wrong way."""


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise RequestError("This is not an object.")
    return {str(key): one for key, one in value.items()}


def _names(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise RequestError("This is not a list.")
    return tuple(str(one) for one in value)


def read_list(path: Path) -> dict[str, Shared]:
    if not path.exists():
        return {}
    folders = _object(json.loads(path.read_text()))
    return {
        name: Shared(
            to_server=_names(_object(shared)["to_server"]),
            both_ways=_names(_object(shared)["both_ways"]),
        )
        for name, shared in folders.items()
    }


def folder_id(note: Path) -> str:
    """A new folder with the same name gets another one. It is no file of the project."""
    if not note.exists():
        note.write_text(uuid.uuid4().hex)
    return note.read_text()


def hide_from_git(root: Path, names: Iterable[str]) -> None:
    """Even if only the settings of the Mac ignore a key, nobody can commit it here."""
    rules = root / ".git/info/exclude"
    rules.parent.mkdir(exist_ok=True)
    text = rules.read_text() if rules.exists() else ""
    missing = [rule for rule in map(_git_rule, names) if rule not in text.splitlines()]
    if missing:
        start = text if not text or text.endswith("\n") else f"{text}\n"
        rules.write_text(start + "".join(f"{rule}\n" for rule in missing))


def _git_rule(name: str) -> str:
    return "/" + NOT_LITERAL_IN_GIT.sub(r"\\\g<0>", name)


class Exchange:
    def __init__(self, work: Path, shared_list: Path) -> None:
        self._work = work
        self._list = shared_list
        self._folders: dict[str, SharedFolder] = {}

    def serve(self, requests: IO[bytes], answers: IO[bytes]) -> None:
        send(answers, GREETING)
        while line := receive_line(requests):
            request = _object(json.loads(line))
            answer, contents = self._answer(request, requests)
            send(answers, answer, contents)

    def _answer(
        self, request: Mapping[str, object], requests: IO[bytes]
    ) -> tuple[dict[str, object], bytes]:
        if request.get("do") == "look":
            return {"folders": self._look()}, b""
        folder, name = str(request.get("folder")), str(request.get("name"))
        shared = read_list(self._list).get(folder, Shared())
        if not shared.may_reach_server(name):
            raise RequestError("This file isn't shared.")
        root, expected = self._work / folder, _text_or_none(request.get("expected"))
        match request.get("do"):
            case "get":
                if not shared.may_come_back(name):
                    raise RequestError("This file goes only to the server.")
                file = read(root, name) or File(b"", 0)
                size, modified = len(file.contents), file.modified
                return {"size": size, "modified": modified}, file.contents
            case "put":
                size = _number(request.get("size"), MAX_FILE_BYTES)
                modified = _number(request.get("modified"), LATEST_TIME)
                new = File(receive_contents(requests, size), modified)
                return {"done": write(root, name, new, expected)}, b""
            case "delete":
                return {"done": delete(root, name, expected)}, b""
            case _:
                raise RequestError("There is no such request.")

    def _look(self) -> dict[str, object]:
        """Of the folders that are there. A project may not have its code yet."""
        found: dict[str, object] = {}
        for name, shared in read_list(self._list).items():
            root = self._work / name
            if EVERYTHING in shared.names:
                root.mkdir(parents=True, exist_ok=True)
                note = root / ".sleipnr-id"
            elif (root / ".git").is_dir():
                hide_from_git(root, shared.names)
                note = root / ".git/sleipnr-id"
            else:
                continue
            look = self._folders.setdefault(name, SharedFolder(root)).look(shared)
            found[name] = {
                "id": folder_id(note),
                "to_server": list(shared.to_server),
                "both_ways": list(shared.both_ways),
                "files": dict(look.files),
                "missing": list(look.missing),
                "links": list(look.links),
                "left_out": dict(look.left_out),
            }
        return found


def _text_or_none(value: object) -> str | None:
    return None if value is None else str(value)


def _number(value: object, most: int) -> int:
    if not isinstance(value, int) or not 0 <= value <= most:
        raise RequestError("This number is not allowed.")
    return value


def main() -> int:
    exchange = Exchange(Path.home() / "work", LISTS / f"{getpass.getuser()}.json")
    try:
        exchange.serve(sys.stdin.buffer, sys.stdout.buffer)
    except (RequestError, FrameError, SharedFolderError, ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
