"""Create, set up and test one client's server.

  uv run infra/server.py plan  private/dev1.json   show what AWS would change; changes nothing
  uv run infra/server.py apply private/dev1.json   create or update the server; AWS charges for it
  uv run infra/server.py join  private/dev1.json   open the server's Tailscale sign-in page
  uv run infra/server.py setup private/dev1.json   install or upgrade the software, prepare the projects
  uv run infra/server.py connect private/dev1.json put each project's Rex on the tailnet
  uv run infra/server.py check private/dev1.json   test that the server is complete and closed
  uv run infra/server.py stop  private/dev1.json   pause it; this closes everything that runs
  uv run infra/server.py start private/dev1.json   start it again
  uv run infra/server.py shell private/dev1.json p1  open a terminal there, as p1 or as ubuntu

For a new server, run apply, join, setup, connect and check in this order. Each can be repeated.
connect prints what to do in the tailnet config before check can pass.
To remove a server, run ./sleipnr remove.
The full guide is in infra/README.md.
"""

from collections.abc import Sequence
from pathlib import Path

from lib import servers
from lib.aws import Aws, describe
from lib.common import ConfigError, exit_code, read_config
from lib.server_config import Server


def run(arguments: Sequence[str]) -> None:
    if len(arguments) == 3 and arguments[0] == "shell":
        _, path, account = arguments
        servers.open_shell(read_config(Server, Path(path)), account)
        return
    if len(arguments) != 2:
        raise ConfigError(__doc__ or "")
    command, path = arguments
    server = read_config(Server, Path(path))
    aws = Aws(server.profile, server.region)
    match command:
        case "plan":
            print(describe(servers.plan(aws, server)))
        case "apply":
            servers.apply(aws, server)
            print("Applied. The server exists, and its firewall is closed.")
        case "join":
            servers.join(aws, server)
        case "setup":
            servers.set_up(server)
            print("Set up. Run connect next, or check if all projects are connected.")
        case "connect":
            servers.connect(server)
        case "check":
            servers.check(aws, server)
        case "start":
            servers.start(aws, server)
        case "stop":
            servers.stop(aws, server)
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
