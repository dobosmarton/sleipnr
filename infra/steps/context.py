"""What all steps need: the screen, the config files, and the ways to reach the outside."""

import subprocess
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from threading import Lock
from typing import Final

from lib import facts, tailscale_api
from lib.aws import Aws, AwsError
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.devices import DeviceError, Tailnet, find_server, read_tailnet
from lib.facts import Facts
from lib.screen import Screen
from lib.server_config import Server
from lib.step import WaitingError
from lib.tailnet_rules import Config
from lib.tailscale_api import TailnetApi

# Tailscale's token lasts an hour. A new one needs the key, and macOS asks you again.
TOKEN_SECONDS: Final = 50 * 60
# AWS says this when CloudFormation gets a sign-in that is too old, although it still
# works for everything else. It can be the answer to a command, or only a stack's event.
OLD_SIGN_IN: Final = "security token included in the request is invalid"


class AsleepError(InfraError):
    pass


@dataclass(slots=True)
class Context:
    screen: Screen
    files: ConfigFiles
    # What happens when Tailscale asks you to confirm your sign-in. Only setup asks you.
    confirm: Callable[[str], None] = facts.open_no_page
    _api: TailnetApi | None = field(default=None, repr=False)
    _api_ends: float = 0
    # Checks run at the same time, and macOS should ask for the key only once.
    _one_at_a_time: Lock = field(default_factory=Lock, repr=False)
    _is_renewed: bool = False
    _renewing: Lock = field(default_factory=Lock, repr=False)

    def server(self) -> Server:
        if not self.files.server_path.exists():
            raise WaitingError("This comes after your answers.")
        return self.files.server()

    def tailnet(self) -> Config:
        if not self.files.tailnet_path.exists():
            raise WaitingError("This comes after your devices.")
        return self.files.tailnet()

    def network(self) -> Tailnet:
        """The devices around this Mac, as Tailscale on this Mac sees them."""
        try:
            return read_tailnet()
        except DeviceError as error:
            raise WaitingError("This comes after your devices.") from error

    def api(self) -> TailnetApi:
        with self._one_at_a_time:
            if self._api is None or time.monotonic() > self._api_ends:
                self._api = tailscale_api.connect(self.tailnet().keychain)
                self._api_ends = time.monotonic() + TOKEN_SECONDS
            return self._api

    def forget_key(self) -> None:
        self._api = None

    def aws(self) -> Aws:
        """The limited sign-in, for the server."""
        server = self.server()
        self._renew_sign_in()
        return Aws(server.profile, server.region)

    def admin(self) -> Aws:
        """Your full sign-in, for what creates a role."""
        server = self.server()
        self._renew_sign_in()
        return Aws(server.admin_profile, server.region)

    def _renew_sign_in(self) -> None:
        """Let one command renew an old sign-in before others start at the same time.

        Each command would renew it on its own, and AWS refuses that many at once.
        """
        server = self.server()
        with self._renewing:
            if self._is_renewed:
                return
            # The check of the sign-in is what tells you if it doesn't work.
            with suppress(AwsError):
                Aws(server.admin_profile, server.region)(["sts", "get-caller-identity"])
            self._is_renewed = True

    def require_awake(self) -> None:
        server = self.server()
        device = find_server(self.network(), server.name)
        if device is None:
            raise WaitingError(f"This comes after {server.name} has joined.")
        if not device.online:
            raise AsleepError(f"{server.name} is asleep. This shows only when awake.")

    def facts(self) -> Facts:
        self.require_awake()
        return facts.look(self.server(), self.tailnet().phone, self.confirm)

    def with_new_sign_in(self, deploy: Callable[[], None]) -> None:
        """Run it, and once more after a new sign-in if the old one is the problem."""
        try:
            deploy()
        except AwsError as error:
            if OLD_SIGN_IN not in str(error):
                raise
            self.screen.say("AWS wants a newer sign-in for this.")
            sign_in(self.admin())
            deploy()


def sign_in(aws: Aws) -> None:
    run_in_terminal(["aws", "login", "--profile", aws.profile, "--region", aws.region])


def run_in_terminal(command: Sequence[str]) -> bool:
    """You see what it shows, and can answer it."""
    return subprocess.run(command, check=False).returncode == 0
