"""Offline tests. No test reaches AWS, Tailscale or a server."""

import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import server
from common import ConfigError, InfraError, read_config
from server import Aws, AwsError, Device, Server, ServerError, Tailnet

EXAMPLE = Path(__file__).parent.parent / "infra" / "server.example.json"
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
        return json.dumps({"Status": "CREATE_COMPLETE", "Changes": changes})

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


class TestConfig:
    @pytest.mark.parametrize(
        "change",
        [
            {"name": "Dev 1"},
            {"image": "latest"},
            {"instance_type": "m7g.large"},
            {"disk_gib": 8},
            {"projects": []},
            {"projects": ["my-client"]},
            {"extra": 1},
        ],
        ids=lambda change: next(iter(change)),
    )
    def test_a_wrong_value_is_refused(
        self, tmp_path: Path, change: dict[str, object]
    ) -> None:
        path = tmp_path / "server.json"
        path.write_text(json.dumps({**json.loads(EXAMPLE.read_text()), **change}))
        with pytest.raises(ConfigError, match=next(iter(change))):
            read_config(Server, path)

    def test_the_values_have_the_names_the_template_uses(self) -> None:
        template = (EXAMPLE.parent / "server.yaml").read_text()
        for name in server.template_values(DEV1):
            assert f"\n  {name}:\n" in template


class TestPlan:
    def test_no_change_is_not_an_error(self) -> None:
        assert server.plan(FakeAws(), DEV1) == []

    def test_any_other_failure_is_an_error(self) -> None:
        aws = FakeAws(reason="Template error")
        with pytest.raises(AwsError, match="Template error"):
            server.plan(aws, DEV1)

    def test_a_replacement_is_pointed_out(self) -> None:
        (change,) = server.plan(FakeAws(replacement="True"), DEV1)
        assert "its data is lost" in str(change)

    @pytest.mark.parametrize("replacement", [None, "False"])
    def test_only_its_own_draft_is_deleted(self, replacement: str | None) -> None:
        aws = FakeAws(replacement=replacement)
        server.plan(aws, DEV1)
        assert aws.drafts == {"made-by-someone-else"}

    @pytest.mark.parametrize("exists", [True, False])
    def test_an_existing_stack_is_never_deleted(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        server.plan(aws, DEV1)
        assert ("delete-stack" in aws.asked) is not exists


class TestApply:
    @pytest.mark.parametrize("exists", [True, False])
    def test_a_change_is_deployed_protected_and_checked(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        server.apply(aws, DEV1)
        order = ["deploy", "set-stack-policy", "describe-security-groups"]
        assert [action for action in aws.asked if action in order] == order

    def test_without_a_change_nothing_is_deployed(self) -> None:
        aws = FakeAws()
        server.apply(aws, DEV1)
        assert "deploy" not in aws.asked
        assert "set-stack-policy" in aws.asked

    def test_an_open_firewall_is_an_error(self) -> None:
        with pytest.raises(ServerError, match="not closed"):
            server.apply(FakeAws(inbound=[{"FromPort": 22}]), DEV1)


class TestTailnet:
    def test_a_device_without_the_tag_is_refused(self) -> None:
        with pytest.raises(ServerError, match="does not have the tag"):
            server.find_server(tailnet_with(device("dev1", [])), "dev1")

    @pytest.mark.parametrize(
        "stranger",
        [device("dev1-p1", [], owner=2), device("dev1-p1", ["tag:server"])],
        ids=["someone else's", "tagged"],
    )
    def test_a_project_that_is_not_yours_is_refused(self, stranger: Device) -> None:
        with pytest.raises(ServerError, match="does not belong to you"):
            server.find_project(tailnet_with(stranger), "dev1-p1")

    def test_a_connected_project_needs_no_sign_in(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ready = tailnet_with(device("dev1", ["tag:server"]), device("dev1-p1", []))
        monkeypatch.setattr(server, "read_tailnet", lambda: ready)
        server.connect(DEV1)
        assert '"p1": "100.64.0.9"' in capsys.readouterr().out

    def test_a_server_that_pauses_during_a_sign_in_is_reported(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        paused = device("dev1", ["tag:server"], online=False)
        signed_in = tailnet_with(paused, device("dev1-p1", []))
        monkeypatch.setattr(server, "read_tailnet", lambda: signed_in)
        with pytest.raises(ServerError, match="paused"):
            server.connect(DEV1)

    @pytest.mark.parametrize(
        ("others", "open_ports", "problem"),
        [
            ([], {443}, "Run connect"),
            ([device("dev1-p1", [], online=False)], {443}, "Run connect"),
            ([device("dev1-p1", [])], set(), "must reach"),
            ([device("dev1-p1", [])], {443, 22}, "must reach"),
        ],
        ids=["missing", "offline", "blocked", "too open"],
    )
    def test_a_project_that_does_not_work_fails_the_check(
        self,
        monkeypatch: pytest.MonkeyPatch,
        others: list[Device],
        open_ports: set[int],
        problem: str,
    ) -> None:
        monkeypatch.setattr(server, "is_open", lambda _, port: port in open_ports)
        with pytest.raises(ServerError, match=problem):
            server.check_project(tailnet_with(*others), "dev1-p1")

    def test_a_paused_server_is_reported(self) -> None:
        paused = tailnet_with(device("dev1", ["tag:server"], online=False))
        with pytest.raises(ServerError, match="Run start"):
            server.online_device(paused, "dev1")

    def test_an_old_device_is_not_taken_for_a_new_server(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        old = tailnet_with(device("dev1", ["tag:server"], online=False))
        monkeypatch.setattr(server, "read_tailnet", lambda: old)
        with pytest.raises(ServerError, match="offline"):
            server.join(FakeAws(), DEV1)

    def test_ssh_accepts_only_the_keys_tailscale_knows(self) -> None:
        dev1 = device("dev1", ["tag:server"])
        command = server.ssh_command(dev1, Path("/keys"), ["echo", "a b"])
        assert "StrictHostKeyChecking=yes" in command
        assert "UserKnownHostsFile=/keys" in command
        assert command[-2:] == ["ubuntu@100.64.0.9", "echo 'a b'"]


class TestOutput:
    def test_the_sign_in_link_is_opened_and_not_printed(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        opened: list[str] = []
        monkeypatch.setattr(server, "open_link", opened.append)
        lines = [f"# To authenticate, visit: {LINK}\n", "ok    test\n"]
        server.show_output(lines, server.print_line)
        printed = capsys.readouterr().out
        assert opened == [LINK]
        assert LINK not in printed
        assert "ok    test" in printed

    def test_a_link_from_the_server_is_never_opened(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        opened: list[str] = []
        monkeypatch.setattr(server, "open_link", opened.append)
        server.show_output(["ok    test\n", f"# visit: {LINK}\n"], server.print_line)
        assert opened == []

    def test_errors_hide_the_account_number(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        failed = subprocess.CompletedProcess[str]([], 1, "", "role 000000000000 denied")
        monkeypatch.setattr(subprocess, "run", lambda *_args, **_options: failed)
        with pytest.raises(AwsError, match="role <account> denied"):
            Aws("profile", "eu-north-1")(["sts", "get-caller-identity"])

    def test_an_unreadable_answer_is_not_shown(self) -> None:
        with pytest.raises(InfraError) as caught:
            server.parse(server.Stacks, f'{{"text": "{LINK}"}}')
        assert LINK not in str(caught.value)
