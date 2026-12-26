"""Create, set up and test one client's server.

  uv run infra/server.py plan  private/dev1.json   show what AWS would change; changes nothing
  uv run infra/server.py apply private/dev1.json   create or update the server; AWS charges for it
  uv run infra/server.py join  private/dev1.json   open the server's Tailscale sign-in page
  uv run infra/server.py setup private/dev1.json   install or upgrade the software, make the accounts
  uv run infra/server.py connect private/dev1.json put each project's Rex on the tailnet
  uv run infra/server.py check private/dev1.json   test that the server is complete and closed
  uv run infra/server.py stop  private/dev1.json   pause it; this closes everything that runs
  uv run infra/server.py start private/dev1.json   start it again

For a new server, run apply, join, setup, connect and check in this order. Each can be repeated.
connect prints what to do in the tailnet config before check can pass.
Removing a server deletes all work on it, so that is not a command here.
The full guide is in infra/README.md.
"""

import os
import re
import shlex
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Final

from common import ConfigError, InfraError, exit_code, read_config
from pydantic import BaseModel, ConfigDict, Field, ValidationError

INFRA: Final = Path(__file__).parent
SERVER_TAG: Final = "tag:server"
MACHINES: Final = "https://login.tailscale.com/admin/machines"
REX_STATUS: Final = """
sudo -H -u "$1" XDG_RUNTIME_DIR="/run/user/$(id -u "$1")" rex server status --json
"""
SIGN_IN_LINK: Final = re.compile(r"https://login\.tailscale\.com/a/[A-Za-z0-9]+")
NO_CHANGES: Final = re.compile(r"didn't contain changes|No updates are to be performed")
ACCOUNT_NUMBER: Final = re.compile(r"(?<!\d)\d{12}(?!\d)")


class AwsError(InfraError):
    pass


class ServerError(InfraError):
    pass


# --- The config file ---


type ProjectName = Annotated[str, Field(pattern=r"^p[1-9][0-9]*$")]


class Server(BaseModel):
    """One server. Changing its image or disk size later would replace it."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{0,30}$")
    profile: str = Field(min_length=1)
    region: str = Field(pattern=r"^[a-z]{2}-[a-z]+-[0-9]$")
    image: str = Field(pattern=r"^ami-[0-9a-f]{17}$")
    instance_type: str = Field(pattern=r"^t4g\.[a-z0-9]+$")
    disk_gib: int = Field(ge=20)
    projects: list[ProjectName] = Field(min_length=1)

    @property
    def stack(self) -> str:
        return f"sleipnr-{self.name}"


# --- AWS ---


class Identity(BaseModel):
    account: str = Field(alias="Account")


class Output(BaseModel):
    key: str = Field(alias="OutputKey")
    value: str = Field(alias="OutputValue")


class Stack(BaseModel):
    status: str = Field(alias="StackStatus")
    outputs: list[Output] = Field(alias="Outputs", default=[])

    def output(self, key: str) -> str:
        for output in self.outputs:
            if output.key == key:
                return output.value
        raise AwsError(f"The stack has no output named {key}.")


class Stacks(BaseModel):
    stacks: list[Stack] = Field(alias="Stacks")


class ResourceChange(BaseModel):
    action: str = Field(alias="Action")
    name: str = Field(alias="LogicalResourceId")
    kind: str = Field(alias="ResourceType")
    replacement: str = Field(alias="Replacement", default="False")

    def __str__(self) -> str:
        warning = {
            "True": "  REPLACES IT: its data is lost",
            "Conditional": "  may replace it: check before you apply",
        }
        note = warning.get(self.replacement, "")
        return f"{self.action:8}{self.name} ({self.kind}){note}"


class Change(BaseModel):
    resource: ResourceChange = Field(alias="ResourceChange")


class Draft(BaseModel):
    """What AWS calls a change set."""

    status: str = Field(alias="Status")
    reason: str = Field(alias="StatusReason", default="")
    changes: list[Change] = Field(alias="Changes", default=[])


class FirewallRules(BaseModel):
    inbound: list[object] = Field(alias="IpPermissions")


class Firewalls(BaseModel):
    firewalls: list[FirewallRules] = Field(alias="SecurityGroups")


class ConsoleOutput(BaseModel):
    text: str = Field(alias="Output", default="")


def parse[T: BaseModel](model: type[T], text: str) -> T:
    try:
        return model.model_validate_json(text)
    except ValidationError:
        # The answer may hold a sign-in link, so it must not reach the message.
        raise InfraError(f"Got an answer that is not a {model.__name__}.") from None


def wait_for[T](what: str, look: Callable[[], T | None], minutes: int = 15) -> T:
    print(f"Waiting for {what} ...", flush=True)
    deadline = time.monotonic() + minutes * 60
    while time.monotonic() < deadline:
        found = look()
        if found is not None:
            return found
        time.sleep(5)
    raise ServerError(f"Gave up after {minutes} minutes waiting for {what}.")


type RunAws = Callable[[Sequence[str]], str]


@dataclass(frozen=True, slots=True)
class Aws:
    """The aws command, signed in with one server's profile."""

    profile: str
    region: str

    def __call__(self, arguments: Sequence[str]) -> str:
        where = ("--profile", self.profile, "--region", self.region, "--output", "json")
        done = subprocess.run(
            ["aws", *arguments, *where],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "AWS_PAGER": ""},
        )
        if done.returncode:
            raise AwsError(ACCOUNT_NUMBER.sub("<account>", done.stderr.strip()))
        return done.stdout


def find_stack(aws: RunAws, server: Server) -> Stack | None:
    try:
        text = aws(["cloudformation", "describe-stacks", "--stack-name", server.stack])
    except AwsError as error:
        if "does not exist" in str(error):
            return None
        raise
    return parse(Stacks, text).stacks[0]


def existing_stack(aws: RunAws, server: Server) -> Stack:
    stack = find_stack(aws, server)
    if stack is None:
        raise ServerError(f"{server.name} does not exist yet. Run apply first.")
    return stack


def build_role(aws: RunAws) -> str:
    identity = parse(Identity, aws(["sts", "get-caller-identity"]))
    return f"arn:aws:iam::{identity.account}:role/sleipnr-build"


def template_values(server: Server) -> dict[str, str]:
    return {
        "Name": server.name,
        "ImageId": server.image,
        "InstanceType": server.instance_type,
        "DiskGiB": str(server.disk_gib),
    }


def read_draft(aws: RunAws, named: Sequence[str]) -> Draft | None:
    """None while AWS is still working on it."""
    draft = parse(Draft, aws(["cloudformation", "describe-change-set", *named]))
    return draft if draft.status in ("CREATE_COMPLETE", "FAILED") else None


def plan(aws: RunAws, server: Server) -> list[ResourceChange]:
    """Let AWS work out the changes in a draft, and delete that draft again."""
    role = build_role(aws)
    is_new = find_stack(aws, server) is None
    stack = ("--stack-name", server.stack)
    named = (*stack, "--change-set-name", f"sleipnr-plan-{time.time_ns()}")
    values = template_values(server).items()
    aws(
        [
            *("cloudformation", "create-change-set", *named),
            *("--change-set-type", "CREATE" if is_new else "UPDATE"),
            *("--template-body", f"file://{INFRA / 'server.yaml'}"),
            *("--role-arn", role),
            *("--tags", f"Key=sleipnr,Value={server.name}"),
            "--parameters",
            *(f"ParameterKey={key},ParameterValue={value}" for key, value in values),
        ]
    )
    try:
        draft = wait_for("AWS to compare", lambda: read_draft(aws, named))
    finally:
        aws(["cloudformation", "delete-change-set", *named])
        if is_new:
            # The draft made an empty stack, which would be in the way later.
            aws(["cloudformation", "delete-stack", *stack, "--role-arn", role])
    if draft.status == "FAILED" and not NO_CHANGES.search(draft.reason):
        raise AwsError(f"AWS could not plan the change: {draft.reason}")
    return [change.resource for change in draft.changes]


def check_firewall(aws: RunAws, stack: Stack) -> None:
    group = ("--group-ids", stack.output("FirewallId"))
    found = parse(Firewalls, aws(["ec2", "describe-security-groups", *group])).firewalls
    if len(found) != 1 or found[0].inbound:
        raise ServerError("The firewall is not closed. It must have no inbound rule.")


def apply(aws: RunAws, server: Server) -> None:
    """Create or update the stack, protect the server, and check that it is closed."""
    stack = ("--stack-name", server.stack)
    if find_stack(aws, server) is None or plan(aws, server):
        values = template_values(server).items()
        aws(
            [
                *("cloudformation", "deploy", *stack),
                *("--template-file", str(INFRA / "server.yaml")),
                *("--role-arn", build_role(aws)),
                *("--tags", f"sleipnr={server.name}"),
                *(
                    "--parameter-overrides",
                    *(f"{key}={value}" for key, value in values),
                ),
            ]
        )
    protection = ("--stack-policy-body", f"file://{INFRA / 'stack-policy.json'}")
    aws(["cloudformation", "set-stack-policy", *stack, *protection])
    check_firewall(aws, existing_stack(aws, server))


# --- The server on the tailnet ---


class Device(BaseModel):
    dns_name: str = Field(alias="DNSName")
    addresses: list[str] = Field(alias="TailscaleIPs")
    online: bool = Field(alias="Online")
    owner: int = Field(alias="UserID")
    tags: list[str] = Field(alias="Tags", default=[])
    host_keys: list[str] = Field(alias="sshHostKeys", default=[])

    @property
    def name(self) -> str:
        return self.dns_name.split(".")[0]

    @property
    def address(self) -> str:
        return self.addresses[0]


class RexTailscale(BaseModel):
    sign_in_link: str | None = Field(alias="auth_url", default=None)


class RexStatus(BaseModel):
    tailscale: RexTailscale


class Tailnet(BaseModel):
    this_mac: Device = Field(alias="Self")
    others: dict[str, Device] | None = Field(alias="Peer", default=None)


def read_tailnet() -> Tailnet:
    done = subprocess.run(
        ["tailscale", "status", "--json"], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise ServerError("Tailscale is not running on this Mac.")
    return parse(Tailnet, done.stdout)


def find_device(tailnet: Tailnet, name: str) -> Device | None:
    devices = (tailnet.others or {}).values()
    return next((device for device in devices if device.name == name), None)


def find_server(tailnet: Tailnet, name: str) -> Device | None:
    """The device must have the server's tag: the access rules apply to the tag."""
    device = find_device(tailnet, name)
    if device and SERVER_TAG not in device.tags:
        raise ServerError(f"{name} does not have the tag {SERVER_TAG}. Do not use it.")
    return device


def find_project(tailnet: Tailnet, name: str) -> Device | None:
    """The device must be yours: Rex lets in its owner, and nobody else."""
    device = find_device(tailnet, name)
    if device and (device.tags or device.owner != tailnet.this_mac.owner):
        raise ServerError(f"{name} does not belong to you. Remove it on {MACHINES}")
    return device


def online_device(tailnet: Tailnet, name: str) -> Device:
    device = find_server(tailnet, name)
    if device is None:
        raise ServerError(f"{name} is not on the tailnet. Run join first.")
    if not device.online:
        raise ServerError(f"{name} is paused or offline. Run start first.")
    return device


def open_link(link: str) -> None:
    """Open a sign-in link without printing it: whoever has it could use it."""
    subprocess.run(["open", link], check=True)


def join(aws: RunAws, server: Server) -> None:
    """Find the sign-in link a new server prints at first boot, and wait for approval."""
    device = find_server(read_tailnet(), server.name)
    if device and device.online:
        print(f"{server.name} is already on the tailnet.")
        return
    if device:
        raise ServerError(
            f"The tailnet has a {server.name} that is offline. If it is paused, run "
            "start. If you removed that server, first remove its device in the console."
        )
    instance = existing_stack(aws, server).output("InstanceId")
    console = ("ec2", "get-console-output", "--instance-id", instance, "--latest")

    def newest_link() -> str | None:
        links = SIGN_IN_LINK.findall(parse(ConsoleOutput, aws(console)).text)
        return links[-1] if links else None

    open_link(wait_for("the server's sign-in link", newest_link))
    print(
        f"Sign in on the page that opened. Then approve {server.name} on "
        f"{MACHINES}, if it shows {SERVER_TAG}."
    )
    wait_for("your approval", lambda: find_server(read_tailnet(), server.name))
    print(f"{server.name} is on the tailnet.")


def ssh_command(device: Device, known_hosts: Path, command: Sequence[str]) -> list[str]:
    """Tailscale checks who connects, and says which host keys the server has."""
    options = {
        "UserKnownHostsFile": known_hosts,
        "StrictHostKeyChecking": "yes",
        "ConnectTimeout": 10,
        "IdentitiesOnly": "yes",
        "IdentityFile": "/dev/null",
    }
    return [
        *("ssh", "-F", "/dev/null"),
        *(part for key, value in options.items() for part in ("-o", f"{key}={value}")),
        f"ubuntu@{device.address}",
        shlex.join(command),
    ]


def show_output(lines: Iterable[str], show: Callable[[str], None]) -> None:
    """Pass on what the server says, but open Tailscale's sign-in link instead.

    Tailscale's own lines start with "# " and come first. A link in any later line is
    only text from the server, and is never opened.
    """
    signing_in = True
    for line in lines:
        signing_in = signing_in and line.startswith("# ")
        if not signing_in:
            show(line)
        elif link := SIGN_IN_LINK.search(line):
            open_link(link[0])
            print("Confirm the sign-in on the page that opened.", flush=True)


def print_line(line: str) -> None:
    print(line, end="", flush=True)


def run_on_server(
    device: Device,
    script: str,
    arguments: Sequence[str],
    show: Callable[[str], None] = print_line,
) -> bool:
    """Run a shell script on the server, as root. True if it succeeded."""
    with tempfile.TemporaryDirectory() as folder:
        known_hosts = Path(folder) / "known_hosts"
        known_hosts.write_text(
            "".join(f"{device.address} {key}\n" for key in device.host_keys)
        )
        source = Path(folder) / "script"
        source.write_text(script)
        command = ["sudo", "bash", "-s", "--", *arguments]
        with (
            source.open() as script_input,
            subprocess.Popen(
                ssh_command(device, known_hosts, command),
                stdin=script_input,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ) as process,
        ):
            show_output(process.stdout or [], show)
        return process.returncode == 0


def is_open(address: str, port: int) -> bool:
    try:
        with socket.create_connection((address, port), timeout=5):
            return True
    except OSError:
        return False


def read_script(name: str) -> str:
    return (INFRA / name).read_text()


def set_up(server: Server) -> None:
    """Run setup.sh on the server."""
    device = online_device(read_tailnet(), server.name)
    arguments = [server.name, *server.projects]
    if not run_on_server(device, read_script("setup.sh"), arguments):
        raise ServerError("The setup did not finish. You can run it again.")


def rex_sign_in_link(host: Device, project: str) -> str | None:
    lines: list[str] = []
    if not run_on_server(host, REX_STATUS, [project], lines.append):
        raise ServerError(f"Rex does not run for {project}. Run setup first.")
    return parse(RexStatus, "".join(lines)).tailscale.sign_in_link


def connect_project(server: Server, project: str) -> Device:
    name = f"{server.name}-{project}"

    def online_project() -> Device | None:
        tailnet = read_tailnet()
        # A server that paused in the meantime never receives the sign-in.
        online_device(tailnet, server.name)
        device = find_project(tailnet, name)
        return device if device and device.online else None

    if device := online_project():
        return device
    host = online_device(read_tailnet(), server.name)
    open_link(
        wait_for(f"{name}'s sign-in link", lambda: rex_sign_in_link(host, project))
    )
    print(
        f"Sign in on the page that opened. Then approve {name} on {MACHINES}, "
        "if it shows you as its owner and has no tag."
    )
    return wait_for(f"your approval and {name} to be online", online_project)


def connect(server: Server) -> None:
    """Sign in each project's Rex, and say which address the access rules need."""
    for project in server.projects:
        device = connect_project(server, project)
        print(f'{device.name} is on the tailnet: "{project}": "{device.address}"')
    print(
        "Put the addresses in your tailnet config, then run tailnet.py plan and apply."
    )


def check_project(tailnet: Tailnet, name: str) -> None:
    device = find_project(tailnet, name)
    if device is None or not device.online:
        raise ServerError(f"FAIL  {name} is not on the tailnet. Run connect.")
    if not is_open(device.address, 443) or is_open(device.address, 22):
        raise ServerError(
            f"FAIL  this Mac must reach port 443 of {name} and not 22. "
            "Is its address in your tailnet config, and did you apply it?"
        )
    print(f"ok    this Mac reaches {name}, and only its Rex")


def check(aws: RunAws, server: Server) -> None:
    """Test from outside first: AWS and this Mac. Then run check.sh on the server."""
    check_firewall(aws, existing_stack(aws, server))
    print("ok    the AWS firewall has no inbound rule")
    tailnet = read_tailnet()
    device = online_device(tailnet, server.name)
    print(f"ok    the server is on the tailnet with {SERVER_TAG}")
    # Port 22 must answer, or a dead connection would look like a closed port.
    if not is_open(device.address, 22) or is_open(device.address, 443):
        raise ServerError("FAIL  this Mac must reach port 22 of the server and not 443")
    print("ok    this Mac reaches only the setup port")
    arguments = [tailnet.this_mac.address, *server.projects]
    if not run_on_server(device, read_script("check.sh"), arguments):
        raise ServerError("At least one test failed.")
    for project in server.projects:
        check_project(tailnet, f"{server.name}-{project}")
    print("All tests passed.")


def start(aws: RunAws, server: Server) -> None:
    """Start a paused server and wait until this Mac can reach it."""
    instance = existing_stack(aws, server).output("InstanceId")
    aws(["ec2", "start-instances", "--instance-ids", instance])

    def back() -> Device | None:
        device = find_server(read_tailnet(), server.name)
        return device if device and is_open(device.address, 22) else None

    wait_for(f"{server.name} to come back", back)
    print(f"{server.name} is running.")


def stop(aws: RunAws, server: Server) -> None:
    """Pause the server. Files stay, running programs are closed."""
    instance = existing_stack(aws, server).output("InstanceId")
    aws(["ec2", "stop-instances", "--instance-ids", instance])
    aws(["ec2", "wait", "instance-stopped", "--instance-ids", instance])
    print(f"{server.name} is paused. AWS now charges only for its disk.")


# --- Commands ---


def run(arguments: Sequence[str]) -> None:
    if len(arguments) != 2:
        raise ConfigError(__doc__ or "")
    command, path = arguments
    server = read_config(Server, Path(path))
    aws = Aws(server.profile, server.region)
    match command:
        case "plan":
            changes = plan(aws, server)
            print("\n".join(map(str, changes)) or "AWS already matches the code.")
        case "apply":
            apply(aws, server)
            print("Applied. The server exists, and its firewall is closed.")
        case "join":
            join(aws, server)
        case "setup":
            set_up(server)
            print("Set up. Run connect next, or check if all projects are connected.")
        case "connect":
            connect(server)
        case "check":
            check(aws, server)
        case "start":
            start(aws, server)
        case "stop":
            stop(aws, server)
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
