"""Letting a new device into the tailnet, but only the one that was just set up."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from lib.common import InfraError, wait_for
from lib.devices import MACHINES
from lib.tailscale_api import ListedDevice, TailnetApi


class ApprovalError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Expected:
    """A server has a tag and no owner. A project has an owner and no tag."""

    name: str
    tags: tuple[str, ...] = ()
    owner: str | None = None

    def matches(self, device: ListedDevice) -> bool:
        return (
            device.name == self.name
            and tuple(device.tags) == self.tags
            and self.owner in (None, device.owner)
        )


def waiting(devices: Sequence[ListedDevice]) -> list[ListedDevice]:
    return [device for device in devices if not device.approved]


def newcomer(
    devices: Sequence[ListedDevice], known: frozenset[str], expected: Expected
) -> ListedDevice | None:
    """The one device that may be approved. Any other new one is an error."""
    new = [device for device in waiting(devices) if device.id not in known]
    for device in new:
        if not expected.matches(device):
            raise ApprovalError(
                f"A device called {device.name} asks to join, but {expected.name} was "
                f"expected. Nothing was approved. Look at it on {MACHINES}"
            )
    if len(new) > 1:
        raise ApprovalError(f"Two devices are called {expected.name}. See {MACHINES}")
    return new[0] if new else None


@dataclass(frozen=True, slots=True)
class Approver:
    """Remembers who was there before, and approves the expected device after that."""

    api: TailnetApi
    expected: Expected
    known: frozenset[str]

    @classmethod
    def before_sign_in(cls, api: TailnetApi, expected: Expected) -> "Approver":
        return cls(api, expected, frozenset(device.id for device in api.devices()))

    def approve_newcomer(self) -> None:
        def look() -> ListedDevice | None:
            return newcomer(self.api.devices(), self.known, self.expected)

        self.api.approve(wait_for("your click on Connect", look))
        print(f"{self.expected.name} is approved.")

    def approve_earlier(self, ask: Callable[[ListedDevice], bool]) -> bool:
        """A sign-in from an interrupted run. Only you can say that it was yours."""
        for device in waiting(self.api.devices()):
            if self.expected.matches(device) and ask(device):
                self.api.approve(device)
                return True
        return False
