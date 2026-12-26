"""Keep one client's Tailscale access rules and device approval in code.

  uv run infra/tailnet.py show  private/dev1.tailnet.json   print the rules; no network, no key
  uv run infra/tailnet.py plan  private/dev1.tailnet.json   compare with Tailscale; changes nothing
  uv run infra/tailnet.py apply private/dev1.tailnet.json   make Tailscale match

The config holds real addresses, so it stays in private/. See tailnet.example.json.
The key is an OAuth client in the macOS Keychain, never in a file or a variable.
"""

import json
from collections.abc import Sequence
from pathlib import Path

from lib.common import ConfigError, exit_code
from lib.tailnet_rules import build_policy, load_config
from lib.tailscale_api import Plan, apply_plan, connect, make_plan


def _show_plan(plan: Plan) -> None:
    print("\n".join(plan.changes) or "Tailscale already matches the code.")


def run(arguments: Sequence[str]) -> None:
    match arguments:
        case ["show", path]:
            print(json.dumps(build_policy(load_config(Path(path))), indent=2))
        case ["plan", path]:
            config = load_config(Path(path))
            _show_plan(make_plan(connect(config.keychain), build_policy(config)))
        case ["apply", path]:
            config = load_config(Path(path))
            tailnet = connect(config.keychain)
            plan = make_plan(tailnet, build_policy(config))
            _show_plan(plan)
            if plan.changes:
                apply_plan(tailnet, plan)
                print("Applied. Tailscale matches the code.")
        case _:
            raise ConfigError(__doc__ or "")


if __name__ == "__main__":
    raise SystemExit(exit_code(run))
