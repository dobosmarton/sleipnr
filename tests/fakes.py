"""What several test files share: an example server, a fake AWS and fake devices."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from lib.aws import AwsError
from lib.common import read_config
from lib.devices import Device, Tailnet
from lib.server_config import Server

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
