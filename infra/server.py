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

import shlex
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from lib.aws import (
    Aws,
    ResourceChange,
    RunAws,
    Stack,
    Template,
    deploy_template,
    describe,
    existing_stack,
    plan_template,
    role_arn,
)
from lib.common import (
    FOR_AWS,
    FOR_SERVER,
    ConfigError,
    InfraError,
    exit_code,
    parse,
    read_config,
    wait_for,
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
    open_link,
    read_tailnet,
)
from lib.remote import run_on_server
from lib.server_config import Server
from pydantic import BaseModel, Field

SETUP_PORT: Final = 22
REX_PORT: Final = 443
REX_STATUS: Final = """
sudo -H -u "$1" XDG_RUNTIME_DIR="/run/user/$(id -u "$1")" rex server status --json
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


def template_values(server: Server) -> dict[str, str]:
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


# --- Connecting and setting up ---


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
    instance = existing_stack(aws, server.stack).output("InstanceId")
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


def read_script(name: str) -> str:
    return (FOR_SERVER / name).read_text()


def set_up(server: Server) -> None:
    """Run setup.sh on the server."""
    device = online_server(read_tailnet(), server.name)
    arguments = [server.name, *server.projects]
    idle_check = f"IDLE_CHECK={shlex.quote(read_script('idle.sh'))}\n"
    if not run_on_server(device, idle_check + read_script("setup.sh"), arguments):
        raise ServerError("The setup did not finish. You can run it again.")


class RexTailscale(BaseModel):
    sign_in_link: str | None = Field(alias="auth_url", default=None)


class RexStatus(BaseModel):
    tailscale: RexTailscale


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
        online_server(tailnet, server.name)
        device = find_project(tailnet, name)
        return device if device and device.online else None

    if device := online_project():
        return device
    host = online_server(read_tailnet(), server.name)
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


def check(aws: RunAws, server: Server) -> None:
    """Test from outside first: AWS and this Mac. Then run check.sh on the server."""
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
    arguments = [tailnet.this_mac.address, *server.projects]
    if not run_on_server(device, read_script("check.sh"), arguments):
        raise ServerError("At least one test failed.")
    for project in server.projects:
        check_project(tailnet, f"{server.name}-{project}")
    print("All tests passed.")


# --- Pausing ---


def start(aws: RunAws, server: Server) -> None:
    """Start a paused server and wait until this Mac can reach it."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
    aws(["ec2", "start-instances", "--instance-ids", instance])

    def back() -> Device | None:
        device = find_server(read_tailnet(), server.name)
        return device if device and is_open(device.address, SETUP_PORT) else None

    wait_for(f"{server.name} to come back", back)
    print(f"{server.name} is running.")


def stop(aws: RunAws, server: Server) -> None:
    """Pause the server. Files stay, running programs are closed."""
    instance = existing_stack(aws, server.stack).output("InstanceId")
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
            print(describe(plan(aws, server)))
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
