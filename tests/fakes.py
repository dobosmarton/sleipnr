"""What several test files share: an example server, a fake AWS and fake devices."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import pairwise
from pathlib import Path
from threading import Thread
from types import MappingProxyType
from urllib.parse import parse_qs

from gatekeeper.github_api import GitHubApi
from gatekeeper.key_check import EXPIRES
from gatekeeper.settings import Settings
from lib.aws import AwsError
from lib.common import read_config
from lib.devices import Device, Tailnet
from lib.server_config import GitHubAccount, Server
from lib.tailnet_rules import Config

INFRA = Path(__file__).parent.parent / "infra"
EXAMPLE = INFRA / "server.example.json"
DEV1 = read_config(Server, EXAMPLE)
LINK = "https://login.tailscale.com/a/abc123"


def shell_function(script: str, name: str) -> str:
    """One function of a shell script, on one line or on several."""
    found = re.search(rf"^{name}\(\) \{{(?:.*\}}|\n[\s\S]*?\n\}})$", script, re.M)
    assert found, f"the script has no {name}"
    return found[0]


CLIENT = GitHubAccount(login="ann-client", name="Ann", email="ann@client.example")
# It answers from the files that FakeGitHub writes. What an account may see depends on the
# token it is asked with, as on GitHub.
FAKE_GH = """#!/bin/bash
cd "$(dirname "$0")"
case "$*" in
  "auth status --json hosts") cat status.json ;;
  "auth token --hostname github.com --user "*)
    [ -d "token-of-$6" ] || { echo "no oauth token found" >&2; exit 1; }
    echo "token-of-$6" ;;
  "api "*)
    cat "$GH_TOKEN/${2//\\//_}.json" 2> /dev/null && exit
    echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
"""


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


@dataclass(slots=True)
class FakeDisks:
    """An AWS that has the server dev1, copies of its disk, and the schedule for them."""

    now: datetime
    # The age of each copy in days, and the tags that differ from those of dev1.
    copies: dict[str, dict[str, object]] = field(default_factory=dict)
    stacks: set[str] = field(default_factory=lambda: {"sleipnr-dev1", "copies-dev1"})
    schedule: dict[str, str] = field(default_factory=lambda: {"State": "ENABLED"})
    schedule_days: float = 30
    replacement_ends: str = "succeeded"
    new_copy: str = "completed"
    done: list[str] = field(default_factory=list)

    def add(
        self, name: str, days: float, state: str = "completed", **tags: str
    ) -> None:
        """A copy of dev1's disk. Nightly ones carry the mark of the schedule."""
        all_tags = {"Name": "dev1", "sleipnr": "dev1", "instance-id": "i-1"}
        all_tags |= {key.replace("_", "-"): value for key, value in tags.items()}
        if name.startswith("night"):
            all_tags["aws:dlm:lifecycle-policy-id"] = "policy-1"
        self.copies[name] = {
            "SnapshotId": name,
            "StartTime": (self.now - timedelta(days=days)).isoformat(),
            "State": state,
            "FullSnapshotSizeInBytes": 12 * 1024**3,
            "Tags": [{"Key": key, "Value": value} for key, value in all_tags.items()],
        }

    def __call__(self, arguments: Sequence[str]) -> str:
        options = dict(pairwise(arguments))
        stack = options.get("--stack-name", "")
        match arguments[1]:
            case "get-caller-identity":
                return '{"Account": "000000000000"}'
            case "describe-stacks":
                return self._describe(stack)
            case "get-template":
                text = (INFRA / "aws/disk_copies.yaml").read_text()
                return json.dumps({"TemplateBody": text})
            case "describe-change-set":
                nothing = "The submitted information didn't contain changes."
                return json.dumps({"Status": "FAILED", "StatusReason": nothing})
            case "deploy":
                self.stacks.add(stack)
                self.done.append(f"deploy {stack}")
            case "delete-stack":
                self.stacks.discard(stack)
                self.done.append(f"delete {stack}")
            case "get-lifecycle-policy":
                since = (self.now - timedelta(days=self.schedule_days)).isoformat()
                return json.dumps({"Policy": {**self.schedule, "DateCreated": since}})
            case "create-snapshots":
                (marked,) = json.loads(options["--tag-specifications"])
                tags = {tag["Key"]: tag["Value"] for tag in marked["Tags"]}
                self.add("by-hand", 0, self.new_copy, instance_id=tags["instance-id"])
                self.done.append("copy")
                return json.dumps({"Snapshots": [self.copies["by-hand"]]})
            case "describe-snapshots":
                return json.dumps({"Snapshots": self._find(options)})
            case "delete-snapshot":
                name = options["--snapshot-id"]
                del self.copies[name]
                self.done.append(f"delete {name}")
            case "start-instances":
                self.done.append("start")
            case "create-replace-root-volume-task":
                self.done.append(f"put back {options['--snapshot-id']}")
                return json.dumps({"ReplaceRootVolumeTask": replacement("pending")})
            case "describe-replace-root-volume-tasks":
                found = replacement(self.replacement_ends)
                return json.dumps({"ReplaceRootVolumeTasks": [found]})
        return ""

    def _describe(self, name: str) -> str:
        if name not in self.stacks:
            raise AwsError(f"Stack with id {name} does not exist")
        outputs = {"InstanceId": "i-1", "ScheduleId": "policy-1"}
        values = {"Name": "dev1", "Keep": "7"}
        stack = {
            "StackStatus": "CREATE_COMPLETE",
            "Outputs": [
                {"OutputKey": key, "OutputValue": value}
                for key, value in outputs.items()
            ],
            "Parameters": [
                {"ParameterKey": key, "ParameterValue": value}
                for key, value in values.items()
            ],
        }
        return json.dumps({"Stacks": [stack]})

    def _find(self, options: Mapping[str, str]) -> list[dict[str, object]]:
        if "--snapshot-ids" in options:
            return [self.copies[options["--snapshot-ids"]]]
        assert options["--owner-ids"] == "self"
        wanted = [
            {"Key": row["Name"].removeprefix("tag:"), "Value": row["Values"][0]}
            for row in json.loads(options["--filters"])
        ]
        return [
            copy
            for copy in self.copies.values()
            if all(tag in as_list(copy["Tags"]) for tag in wanted)
        ]


def replacement(state: str) -> dict[str, str]:
    return {"ReplaceRootVolumeTaskId": "replacevol-1", "TaskState": state}


def as_list(value: object) -> list[object]:
    assert isinstance(value, list)
    return value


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
    options: list[list[str]] = field(default_factory=list)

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
        self.options.append(list(options))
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


@dataclass(frozen=True, slots=True)
class FakeGitHub:
    """A gh of its own, so that no test asks the one on this Mac. Put folder on the PATH."""

    folder: Path

    @classmethod
    def create(cls, folder: Path) -> "FakeGitHub":
        folder.mkdir()
        (folder / "gh").write_text(FAKE_GH)
        (folder / "gh").chmod(0o755)
        fake = cls(folder)
        fake._save_accounts([])
        return fake

    def sign_in(self, login: str, *, works: bool = True, lasts: bool = True) -> None:
        """The last one is the one that gh uses."""
        known = json.loads((self.folder / "status.json").read_text())["hosts"]
        others = [{**one, "active": False} for one in known.get("github.com", [])]
        state = "success" if works else "error"
        new = {"login": login, "active": True, "state": state}
        if not lasts:
            new["tokenExpiresAt"] = "2026-12-30T18:00:00Z"
        self._save_accounts([*others, new])
        (self.folder / f"token-of-{login}").mkdir()
        self._answer(login, "user", {"id": 7, "login": login, "name": None})

    def add(self, repository: str, **may_push: bool) -> None:
        """Those who are not named can't see it. A "_" in a name stands for a "-"."""
        for name, push in may_push.items():
            answer = {"permissions": {"pull": True, "push": push}}
            self._answer(name.replace("_", "-"), f"repos/{repository}", answer)

    def _save_accounts(self, accounts: Sequence[object]) -> None:
        hosts = {"github.com": accounts} if accounts else {}
        (self.folder / "status.json").write_text(json.dumps({"hosts": hosts}))

    def _answer(self, login: str, question: str, answer: object) -> None:
        name = question.replace("/", "_")
        path = self.folder / f"token-of-{login}" / f"{name}.json"
        path.write_text(json.dumps(answer))


@dataclass(frozen=True, slots=True)
class Asked:
    """One request that reached the made-up GitHub."""

    method: str
    path: str
    key: str | None
    content: object


@dataclass(frozen=True, slots=True)
class Answer:
    """Text is sent as it is, everything else as JSON."""

    content: object
    code: int = 200
    location: str | None = None
    # The last day of the key that was used to ask.
    expires: str | None = None


NOT_FOUND = Answer({"message": "Not Found"}, 404)
ONE_REPOSITORY = MappingProxyType({"me/app": "app"})


@dataclass(frozen=True, slots=True)
class FakeApi:
    """GitHub's interface for programs. It knows only the answers that a test gives it.

    An answer can also be a function that gets what was sent.
    """

    address: str
    answers: dict[tuple[str, str], object]
    asked: list[Asked]

    @classmethod
    @contextmanager
    def serve(cls) -> Generator["FakeApi"]:
        answers: dict[tuple[str, str], object] = {}
        asked: list[Asked] = []

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                path, _, query = self.path.partition("?")
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                key = self.headers.get("Authorization")
                content = json.loads(sent) if sent else None
                asked.append(Asked(self.command, path, key, content))
                found = answers.get((self.command, path), NOT_FOUND)
                found = found(content) if callable(found) else found
                answer = found if isinstance(found, Answer) else Answer(found)
                self.send_response(answer.code)
                if answer.location:
                    self.send_header("Location", answer.location)
                if answer.expires:
                    self.send_header(EXPIRES, f"{answer.expires} 09:12:11 UTC")
                self.end_headers()
                self.wfile.write(_as_sent(answer.content, query))

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = answer  # noqa: N815

            def log_message(self, *_: object) -> None:
                """Quiet."""

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            # It looks often whether it should stop, so that no test waits for it.
            Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
            yield cls(f"http://127.0.0.1:{server.server_port}", answers, asked)
            server.shutdown()

    def written(self) -> list[Asked]:
        return [one for one in self.asked if one.method != "GET"]


@dataclass(frozen=True, slots=True)
class GatePrograms:
    """How a server starts the parts of the gatekeeper. There are two versions of it, and the
    same tests check both: today's in Python, and the one in Go that will replace it.
    """

    gate: tuple[str, ...]
    check_push: tuple[str, ...]
    door: tuple[str, ...]
    tools: tuple[str, ...]
    saved_keys: tuple[str, ...]

    @classmethod
    def in_python(cls) -> "GatePrograms":
        python = (sys.executable, "-m")
        check_push = "import sys; from gatekeeper.push import main; sys.exit(main())"
        return cls(
            gate=(*python, "gatekeeper.gate"),
            check_push=(sys.executable, "-c", check_push),
            door=(*python, "gatekeeper.door"),
            tools=(*python, "gatekeeper.mcp"),
            saved_keys=(sys.executable, "-sP", "-m", "gatekeeper.key_check"),
        )

    @classmethod
    def in_go(cls, program: Path) -> "GatePrograms":
        return cls(
            gate=(str(program), "gate"),
            check_push=(str(program), "check-push"),
            door=(str(program), "git-remote"),
            tools=(str(program), "agent-tools"),
            saved_keys=(str(program), "saved-keys"),
        )


def open_repository(api: FakeApi, repository: str, login: str = "me") -> None:
    """To every key: it can change this one, and opens no other that is private."""
    ends = Answer({"login": login}, expires="2027-03-30")
    api.answers["GET", "/user"] = ends
    api.answers["GET", "/user/repos"] = [{"full_name": repository}]
    api.answers["GET", f"/repos/{repository}"] = {}
    api.answers["GET", f"/{repository}.git/info/refs"] = "refs"


def gate_settings(
    root: Path, api: str, repositories: Mapping[str, str] = ONE_REPOSITORY
) -> Settings:
    """For tests that ask only GitHub."""
    return Settings(
        github=api,
        api=api,
        state=root,
        keys=root,
        work=root,
        shared_list=root / "none",
        repositories=repositories,
    )


def open_api(root: Path, api: str, repository: str = "me/app") -> GitHubApi:
    return GitHubApi(gate_settings(root, api), repository)


def _as_sent(content: object, query: str) -> bytes:
    """Lists come in pages, as from GitHub."""
    if isinstance(content, str):
        return content.encode()
    if isinstance(content, list):
        wanted = parse_qs(query)
        size = int(wanted.get("per_page", ["30"])[0])
        start = (int(wanted.get("page", ["1"])[0]) - 1) * size
        content = content[start : start + size]
    return json.dumps(content).encode()
