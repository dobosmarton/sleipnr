"""What the tailnet allows, and who may join it. The program that does it is cmd/sleipnr.

Its code is in internal/mac/tailscale. It holds the key for Tailscale, which never comes here.
"""

import atexit
import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import Lock
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, SecretStr

from lib import mac_program
from lib.common import parse
from lib.config_files import ConfigFiles
from lib.mac_program import MacProgramError

# The program first finishes a key that it is making, and then deletes the access token
# that you lent it. Each may take a minute.
ENDS_WITHIN_SECONDS: Final = 130
ENDED: Final = "The program for Tailscale has ended."


class NotAllowedError(MacProgramError):
    """The key works, but lacks a right."""


class EndedError(MacProgramError):
    """The program is gone. After Ctrl-C, that is so on purpose."""


class Reply[T](BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: T
    lacks_right: bool


class Problem(BaseModel):
    model_config = ConfigDict(frozen=True)

    problem: str = ""
    lacks_right: bool


class Key(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    state: Literal["missing", "refused", "works"]
    # Rights that it needs and doesn't have.
    lacks: list[str]


class MadeKey(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    description: str
    # What happened to the keys from earlier runs.
    older: Literal["none", "deleted", "stay"]


class WaitingDevice(BaseModel):
    """It asked to join before this run. Only you can say whether it is yours."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    since: str


@dataclass(slots=True)
class Tailscale:
    """One conversation with the program, which starts with the first question."""

    files: ConfigFiles
    _program: subprocess.Popen[str] | None = field(default=None, repr=False)
    # Somebody stopped waiting for an answer. It would be taken for the next one.
    _is_cut_off: bool = False
    # Checks run at the same time, and each answer belongs to one question.
    _one_at_a_time: Lock = field(default_factory=Lock, repr=False)

    # --- The key ---

    def has_key(self) -> bool:
        """macOS doesn't ask you for this."""
        return self._ask(Reply[bool], "has key")

    def look_at_key(self) -> Key:
        return self._ask(Reply[Key], "look at key")

    def delete_key(self) -> None:
        self._do("delete key")

    def lend(self, token: SecretStr) -> None:
        """Your access token. Call give_back when done, also after an error."""
        self._do("lend", token=token.get_secret_value())

    def has_tag(self) -> bool:
        return self._ask(Reply[bool], "has tag")

    def add_tag(self) -> None:
        self._do("add tag")

    def make_key(self) -> MadeKey:
        """The limited key. It goes into the Keychain."""
        return self._ask(Reply[MadeKey], "make key")

    def give_back(self) -> bool:
        """Delete the access token. False if you have to do that yourself."""
        return self._ask(Reply[bool], "give back")

    # --- The rules ---

    def names_are_on(self) -> bool:
        return self._ask(Reply[bool], "names are on")

    def turn_on_names(self) -> None:
        self._do("turn on names")

    def plan(self) -> list[str]:
        """What would change. Empty if Tailscale matches the code."""
        return self._ask(Reply[list[str]], "plan")

    def apply(self) -> None:
        """Exactly the plan from before, and no newer one."""
        self._do("apply")

    def update(self) -> None:
        """For a change that you agreed to already."""
        self._do("update")

    def trust(self, projects: Sequence[str]) -> None:
        """Only the file accounts of these need no confirmation. It also saves that."""
        self._do("trust", projects=[*projects])

    def close_network(self) -> None:
        """Afterwards, nothing in the tailnet reaches anything."""
        self._do("close")

    # --- Devices ---

    def expect_server(self, name: str) -> list[WaitingDevice]:
        """From now on, only this one may join. The answer has those from before."""
        return self._ask(Reply[list[WaitingDevice]], "expect server", device=name)

    def expect_project(self, name: str) -> list[WaitingDevice]:
        return self._ask(Reply[list[WaitingDevice]], "expect project", device=name)

    def approve_earlier(self, device: WaitingDevice) -> None:
        self._do("approve earlier", id=device.id)

    def approve_newcomer(self) -> bool:
        """False if nobody new is there yet. Any other device than expected is an error."""
        return self._ask(Reply[bool], "approve newcomer")

    def find_devices(self, names: Sequence[str]) -> list[str]:
        return self._ask(Reply[list[str]], "find devices", names=[*names])

    def remove_devices(self, names: Sequence[str]) -> None:
        self._do("remove devices", names=[*names])

    # --- The conversation ---

    def end(self) -> bool:
        """Whether it ended well. Then it gave your access token back, and told you."""
        if self._program is None:
            return True
        try:
            # It ends by itself when nobody can ask any more.
            self._program.communicate(timeout=ENDS_WITHIN_SECONDS)
        except subprocess.TimeoutExpired:
            return False
        self._is_cut_off = True
        return self._program.returncode == 0

    def _do(self, what: str, **details: str | list[str]) -> None:
        self._ask(Reply[None], what, **details)

    def _ask[T](self, kind: type[Reply[T]], what: str, **details: str | list[str]) -> T:
        line = self._answer_to(json.dumps({"do": what, **details}))
        found = parse(Problem, line)
        if found.problem:
            raise (NotAllowedError if found.lacks_right else MacProgramError)(
                found.problem
            )
        return parse(kind, line).answer

    def _answer_to(self, question: str) -> str:
        with self._one_at_a_time:
            if self._is_cut_off:
                raise EndedError(ENDED)
            program = self._program or self._start()
            assert program.stdin is not None
            assert program.stdout is not None
            self._is_cut_off = True
            try:
                program.stdin.write(f"{question}\n")
                program.stdin.flush()
                line = program.stdout.readline()
            except BrokenPipeError:
                line = ""
            if not line:
                raise EndedError(ENDED)
            self._is_cut_off = False
            return line

    def _start(self) -> subprocess.Popen[str]:
        path = str(self.files.server_path)
        self._program = mac_program.start("tailnet", "serve", path)
        # However the wizard ends, the program should be done before it.
        atexit.register(self.end)
        return self._program
