"""The account of a project that can only exchange shared files, and how this Mac uses it.

The other side is scripts/exchange.py. It runs with the project's rights, so an agent can
make it say anything: every answer is checked here before it is believed.
"""

import subprocess
from collections.abc import Generator, Mapping
from contextlib import contextmanager, suppress
from threading import Timer
from typing import IO, Final

from pydantic import BaseModel, Field

from lib.common import InfraError, file_account, parse
from lib.devices import Device
from lib.frames import LATEST_TIME, FrameError, receive_contents, receive_line, send
from lib.remote import known_hosts_of, ssh_command
from lib.shared_folder import MAX_FILE_BYTES, MAX_FILES, File

GREETING: Final = '{"sleipnr": "shared files"}'
ANSWER_WITHIN_SECONDS: Final = 60
# A large file may take longer, but no connection should be slower than this.
MIN_BYTES_PER_SECOND: Final = 250_000


class ExchangeError(InfraError):
    pass


class ServerFolder(BaseModel):
    """One project folder on the server. Another ID means that it is a new one."""

    id: str = Field(max_length=64)
    # Which files the server takes for shared.
    to_server: list[str]
    both_ways: list[str]
    files: dict[str, str] = Field(max_length=MAX_FILES)
    missing: list[str]
    links: list[str]
    left_out: dict[str, str] = Field(max_length=MAX_FILES)


class LookAnswer(BaseModel):
    folders: dict[str, ServerFolder]


class GetAnswer(BaseModel):
    size: int = Field(ge=0, le=MAX_FILE_BYTES)
    modified: int = Field(ge=0, le=LATEST_TIME)


class DoneAnswer(BaseModel):
    done: bool


class Exchange:
    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    def greet(self) -> None:
        with self._in_time() as (_, answers):
            if self._line(answers).strip() != GREETING:
                raise ExchangeError("The server's file account gave a wrong answer.")

    def look(self) -> dict[str, ServerFolder]:
        return self._ask(LookAnswer, {"do": "look"}).folders

    def get(self, folder: str, name: str) -> File:
        with self._in_time() as (requests, answers):
            send(requests, {"do": "get", "folder": folder, "name": name})
            about = parse(GetAnswer, self._line(answers))
            return File(receive_contents(answers, about.size), about.modified)

    def put(self, folder: str, name: str, new: File, expected: str | None) -> bool:
        """False if the file there changed since you looked."""
        place = {"folder": folder, "name": name, "expected": expected}
        about = {"size": len(new.contents), "modified": new.modified}
        return self._ask(DoneAnswer, {"do": "put", **place, **about}, new.contents).done

    def delete(self, folder: str, name: str, expected: str | None) -> bool:
        file = {"folder": folder, "name": name, "expected": expected}
        return self._ask(DoneAnswer, {"do": "delete", **file}).done

    def _ask[T: BaseModel](
        self, answer: type[T], request: Mapping[str, object], contents: bytes = b""
    ) -> T:
        with self._in_time(len(contents)) as (requests, answers):
            send(requests, request, contents)
            return parse(answer, self._line(answers))

    @staticmethod
    def _line(answers: IO[bytes]) -> str:
        line = receive_line(answers)
        if line is None:
            raise ExchangeError("The server closed the exchange of shared files.")
        return line.decode(errors="replace")

    @contextmanager
    def _in_time(self, size: int = 0) -> Generator[tuple[IO[bytes], IO[bytes]]]:
        """The other side could otherwise keep this Mac waiting forever."""
        requests, answers = self._process.stdin, self._process.stdout
        if requests is None or answers is None:
            raise ExchangeError("There is no connection.")
        seconds = ANSWER_WITHIN_SECONDS + size / MIN_BYTES_PER_SECOND
        too_late = Timer(seconds, self._process.kill)
        too_late.start()
        try:
            yield requests, answers
        except (FrameError, OSError) as error:
            raise ExchangeError(f"The exchange broke off: {error}") from error
        finally:
            too_late.cancel()


@contextmanager
def open_exchange(device: Device, project: str) -> Generator[Exchange]:
    """It never asks you anything, so it also works in the background."""
    with known_hosts_of(device) as known_hosts:
        command = ssh_command(device, known_hosts, ["files"], file_account(project))
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                exchange = Exchange(process)
                exchange.greet()
                yield exchange
            finally:
                process.kill()
                _forget_unsent(process)


def _forget_unsent(process: subprocess.Popen[bytes]) -> None:
    """Python sends what is left when it closes a connection. If that is broken, the error
    would hide the one that says what happened."""
    if process.stdin:
        with suppress(BrokenPipeError):
            process.stdin.close()
