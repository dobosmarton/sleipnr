"""Creating, connecting, testing and pausing one client's server."""

import hashlib
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Final

from pydantic import BaseModel, Field

from lib.aws import (
    ResourceChange,
    RunAws,
    Stack,
    Template,
    delete_stack,
    deploy_template,
    existing_stack,
    plan_template,
    role_arn,
)
from lib.common import (
    FOR_AWS,
    FOR_SERVER,
    ConfigError,
    InfraError,
    parse,
    wait_for,
    wait_until,
)
from lib.devices import (
    MACHINES,
    SERVER_TAG,
    SIGN_IN_LINK,
    Device,
    Tailnet,
    find_project,
    find_server,
    is_open,
    online_server,
    read_tailnet,
)
from lib.door_test import possible_misuse
from lib.go_programs import SERVER_CODE, SERVER_PROGRAM
from lib.progress import working
from lib.remote import ADMIN, open_terminal, run_on_server, send_to_server
from lib.server_config import Server
from lib.shared_list import shared_list
from lib.sign_in import open_sign_in_page

SETUP_PORT: Final = 22
REX_PORT: Final = 443
SHELL: Final = ("bash", "-l")
SETUP_FOLDER: Final = "/var/lib/sleipnr/setup"
# The program comes from this Mac each time, so it always fits the code here and not the last
# setup. Two at once don't disturb each other.
RUN_PROGRAM: Final = f"""
install -d -m 0700 {SETUP_FOLDER}
program=$(mktemp {SETUP_FOLDER}/program.XXXXXX)
trap 'rm -f "$program"' EXIT
cat > "$program"
chmod 0700 "$program"
"$program" "$@" < /dev/null
"""
# Started by the account's own services, so it is in the project's network and sees what
# the project's programs see.
PROJECT_SHELL: Final = (
    *("systemd-run", "--user", "--quiet", "--collect"),
    *("--pty", "--pipe"),  # a terminal if there is one, and otherwise a plain pipe
    *("--property=UMask=0077", *SHELL),
)
REX_STATUS: Final = """
sudo -H -u "$1" XDG_RUNTIME_DIR="/run/user/$(id -u "$1")" rex server status --json
"""


# A moment later, because it cuts off whoever is connected.
# Without AccuracySec, systemd may wait up to a minute longer.
RESTART_TAILSCALE: Final = """
touch /run/sleipnr-before-restart
systemd-run --quiet --collect --on-active=2 --timer-property=AccuracySec=1s \\
  systemctl restart tailscaled.service
"""
HAS_RESTARTED: Final = """
started=$(systemctl show -p ActiveEnterTimestamp --value tailscaled.service)
[ "$(date -d "$started" +%s)" -gt "$(stat -c %Y /run/sleipnr-before-restart)" ]
"""


class ServerError(InfraError):
    pass


# --- AWS ---


class FirewallRules(BaseModel):
    inbound: list[object] = Field(alias="IpPermissions")


class Firewalls(BaseModel):
    firewalls: list[FirewallRules] = Field(alias="SecurityGroups")


class ConsoleOutput(BaseModel):
    text: str = Field(alias="Output", default="")


class State(BaseModel):
    name: str = Field(alias="Name")


class Instance(BaseModel):
    state: State = Field(alias="State")


class Reservation(BaseModel):
    instances: list[Instance] = Field(alias="Instances")


class Reservations(BaseModel):
    reservations: list[Reservation] = Field(alias="Reservations")


def template_values(server: Server) -> dict[str, str]:
    if server.image is None:
        raise ConfigError(f"The config of {server.name} has no image yet.")
    return {
        "Name": server.name,
        "ImageId": server.image,
        "InstanceType": server.instance_type,
        "DiskGiB": str(server.disk_gib),
    }


def template(aws: RunAws, server: Server) -> Template:
    return Template(
        stack=server.stack,
        file="server.yaml",
        values=template_values(server),
        server=server.name,
        role=role_arn(aws, "sleipnr-build"),
    )


def plan(aws: RunAws, server: Server) -> list[ResourceChange]:
    return plan_template(aws, template(aws, server))


def check_firewall(aws: RunAws, stack: Stack) -> None:
    group = ("--group-ids", stack.output("FirewallId"))
    found = parse(Firewalls, aws(["ec2", "describe-security-groups", *group])).firewalls
    if len(found) != 1 or found[0].inbound:
        raise ServerError("The firewall is not closed. It must have no inbound rule.")


def apply(aws: RunAws, server: Server) -> None:
    """Create or update the stack, protect the server, and check that it is closed."""
    deploy_template(aws, template(aws, server))
    protection = ("--stack-policy-body", f"file://{FOR_AWS / 'stack-policy.json'}")
    stack = ("--stack-name", server.stack)
    aws(["cloudformation", "set-stack-policy", *stack, *protection])
    check_firewall(aws, existing_stack(aws, server.stack))


def is_running(aws: RunAws, server: Server) -> bool:
    instance = existing_stack(aws, server.stack).output("InstanceId")
    asked = aws(["ec2", "describe-instances", "--instance-ids", instance])
    (reservation,) = parse(Reservations, asked).reservations
    return reservation.instances[0].state.name == "running"


# --- Connecting and setting up ---


type Approve = Callable[[], None]


def ask_to_approve(name: str, looks_right: str) -> Approve:
    def ask() -> None:
        print(f"Then approve {name} on {MACHINES}, if it {looks_right}.")

    return ask


def open_connect_page(name: str, link: str) -> None:
    """Tailscale's page. Signing in there is not enough, and easily looks like it is."""
    open_sign_in_page(
        link,
        "On the page that opened:\n"
        "  1. Sign in, if it asks.\n"
        f"  2. Check that it shows the device {name}, and click Connect.",
    )


def join(aws: RunAws, server: Server, approve: Approve | None = None) -> None:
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
    instance = existing_stack(aws, server.stack).output("InstanceId")
    console = ("ec2", "get-console-output", "--instance-id", instance, "--latest")

    def newest_link() -> str | None:
        links = SIGN_IN_LINK.findall(parse(ConsoleOutput, aws(console)).text)
        return links[-1] if links else None

    link = wait_for("the server's sign-in link", newest_link)
    open_connect_page(server.name, link)
    (approve or ask_to_approve(server.name, f"shows {SERVER_TAG}"))()
    wait_for(f"{server.name} to join", lambda: find_server(read_tailnet(), server.name))
    print(f"{server.name} is on the tailnet.")


def open_shell(server: Server, account: str) -> None:
    """Unlike plain ssh, this also trusts a server that was built again.

    Its identity comes from Tailscale, not from what this Mac remembers.
    """
    accounts = [*server.projects, ADMIN]
    if account not in accounts:
        raise ServerError(f"{server.name} has no {account}. It has: {accounts}")
    command = SHELL if account == ADMIN else PROJECT_SHELL
    open_terminal(online_server(read_tailnet(), server.name), account, command)


def read_script(name: str) -> str:
    return (FOR_SERVER / name).read_text()


def setup_id(server: Server) -> str:
    """It changes with everything that a setup of this server does."""
    described = "\0".join([SERVER_CODE.fingerprint(), server.name, *server.projects])
    return hashlib.sha256(described.encode()).hexdigest()[:16]


def set_up(server: Server) -> None:
    device = online_server(read_tailnet(), server.name)
    order = ("setup", setup_id(server), server.name, *server.projects)
    if not run_program(device, f"Installing on {server.name}", *order):
        raise ServerError("The setup did not finish. You can run it again.")


def run_program(device: Device, what: str, *arguments: str) -> bool:
    """Run one part of the program on the server, as root. True if it succeeded."""
    command = ("sudo", "bash", "-euc", RUN_PROGRAM, "bash", *arguments)
    with tempfile.TemporaryDirectory() as folder:
        with working(f"Building the program for {device.name}"):
            program = SERVER_PROGRAM.build(Path(folder))
        with working(what), program.open("rb") as source:
            return send_to_server(device, ADMIN, command, source)


def share(server: Server, project: str) -> None:
    """Tell the server which files a project shares. Only the admin's account may."""
    device = online_server(read_tailnet(), server.name)
    arguments = [project, shared_list(server, project)]
    if not run_on_server(device, read_script("share.sh"), arguments):
        raise ServerError(f"The server did not save what {project} shares.")


def restart_tailscale(server: Server) -> None:
    """It takes new settings only at its start. The projects have their own and stay on."""
    device = online_server(read_tailnet(), server.name)
    if not run_on_server(device, RESTART_TAILSCALE, []):
        raise ServerError("Tailscale on the server did not restart.")

    def has_restarted() -> bool:
        return run_on_server(device, HAS_RESTARTED, [], lambda _line: None)

    wait_until("Tailscale on the server to restart", has_restarted, minutes=5)


class RexTailscale(BaseModel):
    sign_in_link: str | None = Field(alias="auth_url", default=None)


class RexStatus(BaseModel):
    tailscale: RexTailscale


def rex_sign_in_link(host: Device, project: str) -> str | None:
    lines: list[str] = []
    if not run_on_server(host, REX_STATUS, [project], lines.append):
        raise ServerError(f"Rex does not run for {project}. Run setup first.")
    return parse(RexStatus, "".join(lines)).tailscale.sign_in_link


def project_device(server: Server, project: str) -> str:
    return f"{server.name}-{project}"


def connect_project(
    server: Server, project: str, approve: Approve | None = None
) -> Device:
    name = project_device(server, project)

    def online_project() -> Device | None:
        tailnet = read_tailnet()
        # A server that paused in the meantime never receives the sign-in.
        online_server(tailnet, server.name)
        device = find_project(tailnet, name)
        return device if device and device.online else None

    def device_or_link() -> Device | str | None:
        # A device that was approved a moment ago needs no link: it just comes online.
        return online_project() or rex_sign_in_link(host, project)

    host = online_server(read_tailnet(), server.name)
    found = wait_for(f"{name} or its sign-in link", device_or_link)
    if isinstance(found, Device):
        return found
    open_connect_page(name, found)
    looks_right = "shows you as its owner and has no tag"
    (approve or ask_to_approve(name, looks_right))()
    return wait_for(f"{name} to be online", online_project)


def connect(server: Server) -> None:
    """Sign in each project's Rex, and say which address the access rules need."""
    for project in server.projects:
        device = connect_project(server, project)
        print(f'{device.name} is on the tailnet: "{project}": "{device.address}"')
    print(
        "Put the addresses in your tailnet config. Then run plan and apply of "
        "go run ./cmd/sleipnr tailnet."
    )


# --- Testing ---


def check_project(tailnet: Tailnet, name: str) -> None:
    device = find_project(tailnet, name)
    if device is None or not device.online:
        raise ServerError(f"FAIL  {name} is not on the tailnet. Run connect.")
    if not is_open(device.address, REX_PORT) or is_open(device.address, SETUP_PORT):
        raise ServerError(
            f"FAIL  this Mac must reach port {REX_PORT} of {name} and not {SETUP_PORT}. "
            "Is its address in your tailnet config, and did you apply it?"
        )
    print(f"ok    this Mac reaches {name}, and only its Rex")


def check_file_account(host: Device, project: str) -> None:
    if misuse := possible_misuse(host, project):
        raise ServerError(
            f"FAIL  {project}'s file account does not refuse this: {', '.join(misuse)}"
        )
    print(f"ok    {project}'s file account refuses commands, terminals and tunnels")


def check(aws: RunAws, server: Server) -> None:
    """Test from outside first: AWS and this Mac. Then test on the server itself."""
    check_firewall(aws, existing_stack(aws, server.stack))
    print("ok    the AWS firewall has no inbound rule")
    tailnet = read_tailnet()
    device = online_server(tailnet, server.name)
    print(f"ok    the server is on the tailnet with {SERVER_TAG}")
    # The setup port must answer, or a dead connection would look like a closed port.
    if not is_open(device.address, SETUP_PORT) or is_open(device.address, REX_PORT):
        raise ServerError(
            f"FAIL  this Mac must reach port {SETUP_PORT} of the server and not {REX_PORT}"
        )
    print("ok    this Mac reaches only the setup port")
    tests = ("check", tailnet.this_mac.address, *server.projects)
    if not run_program(device, f"Testing {server.name}", *tests):
        raise ServerError("At least one test failed.")
    for project in server.projects:
        check_project(tailnet, project_device(server, project))
    for project in server.sharing_projects:
        check_file_account(device, project)
    print("All tests passed.")


# --- Pausing ---


def start(aws: RunAws, server: Server) -> None:
    """Start a paused server and wait until this Mac can reach it."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
    aws(["ec2", "start-instances", "--instance-ids", instance])
    wait_until_back(server)
    print(f"{server.name} is running.")


def wait_until_back(server: Server) -> None:
    def back() -> Device | None:
        device = find_server(read_tailnet(), server.name)
        return device if device and is_open(device.address, SETUP_PORT) else None

    wait_for(f"{server.name} to come back", back)


def stop(aws: RunAws, server: Server) -> None:
    """Pause the server. Files stay, running programs are closed."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
    with working(f"Pausing {server.name}"):
        aws(["ec2", "stop-instances", "--instance-ids", instance])
        aws(["ec2", "wait", "instance-stopped", "--instance-ids", instance])
    print(f"{server.name} is paused. AWS now charges only for its disk.")


# --- Removing ---


def delete(aws: RunAws, server: Server) -> None:
    """Delete the server with its disk and all files on it. There is no way back."""
    delete_stack(aws, server.stack, role_arn(aws, "sleipnr-build"))
