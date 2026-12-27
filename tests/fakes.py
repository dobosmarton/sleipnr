"""What several test files share: an example server, a fake AWS and fake devices."""

import json
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from lib.aws import AwsError
from lib.common import read_config
from lib.devices import Device, Tailnet
from lib.server_config import Server
from lib.tailnet_rules import Config

INFRA = Path(__file__).parent.parent / "infra"
EXAMPLE = INFRA / "server.example.json"
DEV1 = read_config(Server, EXAMPLE)
LINK = "https://login.tailscale.com/a/abc123"


@dataclass(slots=True)
class FakeAws:
    """Answers like the aws command, and remembers what it was asked to do."""

    exists: bool = True
    replacement: str | None = None
    reason: str = "The submitted information didn't contain changes."
    inbound: list[object] = field(default_factory=list)
    drafts: set[str] = field(default_factory=lambda: {"made-by-someone-else"})
    asked: list[str] = field(default_factory=list)

    def __call__(self, arguments: Sequence[str]) -> str:
        action = arguments[1]
        self.asked.append(action)
        match action:
            case "get-caller-identity":
                return '{"Account": "000000000000"}'
            case "create-change-set":
                self.drafts.add(self._draft_name(arguments))
            case "describe-change-set":
                return self._describe_draft()
            case "delete-change-set":
                self.drafts.remove(self._draft_name(arguments))
            case "deploy":
                self.exists = True
            case "describe-stacks":
                return self._describe_stack()
            case "describe-security-groups":
                return json.dumps({"SecurityGroups": [{"IpPermissions": self.inbound}]})
        return ""

    def _draft_name(self, arguments: Sequence[str]) -> str:
        return arguments[arguments.index("--change-set-name") + 1]

    def _describe_draft(self) -> str:
        if self.replacement is None:
            return json.dumps({"Status": "FAILED", "StatusReason": self.reason})
        change = {
            "Action": "Modify",
            "LogicalResourceId": "Server",
            "ResourceType": "AWS::EC2::Instance",
            "Replacement": self.replacement,
        }
        changes = [{"ResourceChange": change}]
        # AWS sends null here when all is well.
        done = {"Status": "CREATE_COMPLETE", "StatusReason": None}
        return json.dumps({**done, "Changes": changes})

    def _describe_stack(self) -> str:
        if not self.exists:
            raise AwsError("Stack with id sleipnr-dev1 does not exist")
        outputs = {"InstanceId": "i-1", "FirewallId": "sg-1"}
        rows = [{"OutputKey": k, "OutputValue": v} for k, v in outputs.items()]
        stack = {"StackStatus": "CREATE_COMPLETE", "Outputs": rows}
        return json.dumps({"Stacks": [stack]})


def device(name: str, tags: list[str], online: bool = True, owner: int = 1) -> Device:
    return Device(
        DNSName=f"{name}.example.ts.net.",
        TailscaleIPs=["100.64.0.9"],
        Online=online,
        UserID=owner,
        Tags=tags,
        sshHostKeys=["ssh-ed25519 AAAA"],
    )


def tailnet_with(*others: Device) -> Tailnet:
    peers = {str(number): other for number, other in enumerate(others)}
    return Tailnet(Self=device("mac", []), Peer=peers)


def config_with(count: int) -> Config:
    """A config with this many projects on the tailnet, and one that is not on it yet."""
    projects = {f"p{n}": f"100.64.1.{n}" for n in range(1, count + 1)}
    return Config(
        keychain="test",
        login="you@example.com",
        mac="100.64.0.1",
        phone="100.64.0.2",
        projects={**projects, f"p{count + 1}": ""},
    )


@dataclass(slots=True)
class FakeScreen:
    """Gives prepared answers, and remembers what was shown."""

    answers: list[str] = field(default_factory=list)
    says_yes: bool = True
    shown: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    def heading(self, text: str) -> None:
        self.shown.append(text)

    def say(self, text: str) -> None:
        self.shown.append(text)

    def your_turn(self, text: str) -> None:
        self.shown.append(f"your turn: {text}")

    def done(self, text: str) -> None:
        self.shown.append(f"done: {text}")

    def missing(self, text: str) -> None:
        self.shown.append(f"missing: {text}")

    def unknown(self, text: str) -> None:
        self.shown.append(f"unknown: {text}")

    def confirm(self, question: str) -> bool:
        self.questions.append(question)
        return self.says_yes

    def ask(self, question: str, pattern: str, default: str = "") -> str:
        self.questions.append(question)
        answer = self.answers.pop(0) if self.answers else default
        assert re.fullmatch(pattern, answer)
        return answer

    def ask_secret(self, question: str) -> str:
        self.questions.append(question)
        return self.answers.pop(0)

    def choose(self, question: str, options: Sequence[str], default: str) -> str:
        self.questions.append(question)
        answer = self.answers.pop(0) if self.answers else default
        assert answer in options
        return answer

    def wait_for_enter(self, text: str) -> None:
        self.your_turn(text)

    def open_page(self, address: str) -> None:
        self.shown.append(address)


@dataclass(frozen=True, slots=True)
class Repository:
    """A real one, with a commit on main."""

    folder: Path

    @classmethod
    def create(cls, folder: Path) -> "Repository":
        folder.mkdir(parents=True)
        repository = cls(folder)
        repository.git("init", "--quiet", "--initial-branch=main")
        repository.git("config", "user.name", "Ann")
        repository.git("config", "user.email", "ann@example.com")
        repository.write("kept.txt", "one")
        repository.write(".gitignore", ".env\ndata/\nbuild/\n")
        repository.commit()
        return repository

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", self.folder, *arguments],
            capture_output=True,
            text=True,
            check=True,
            # Without your own settings, such as one that signs each commit.
            env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"},
        ).stdout.strip()

    def write(self, name: str, text: str) -> None:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self) -> None:
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "Change")
