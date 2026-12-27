"""Offline tests of removing a server. Nothing real is ever touched."""

import json
from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, config_with
from lib import phone_list, rex, servers, watcher
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.devices import DeviceError
from lib.keychain import KeychainError
from lib.phone_list import PhoneList
from lib.tailscale_api import KeyRefusedError, NotAllowedError
from steps import removal
from steps.context import Context
from steps.removal import Item


@pytest.fixture
def context(tmp_path: Path) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    return Context(FakeScreen(), files)


@pytest.fixture
def screen(context: Context) -> FakeScreen:
    assert isinstance(context.screen, FakeScreen)
    return context.screen


@pytest.fixture
def removed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Three things: one is there, one is not, and one the key may not remove."""
    removed: list[str] = []

    def refuse() -> None:
        raise NotAllowedError("no")

    items = [
        Item("devices", lambda: True, refuse),
        Item("server", lambda: True, lambda: removed.append("server")),
        Item("roles", lambda: False, lambda: removed.append("roles")),
    ]
    monkeypatch.setattr(removal, "items", lambda _context: items)
    return removed


@pytest.fixture(autouse=True)
def signed_in_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(removal, "is_signed_in", lambda _aws: True)
    monkeypatch.setattr(removal, "read_item", lambda _service: None)


@pytest.mark.parametrize("typed", ["", "y", "yes", "DEV1", "dev2"])
def test_only_the_exact_name_deletes(
    context: Context, screen: FakeScreen, removed: list[str], typed: str
) -> None:
    screen.answers = [typed]
    with pytest.raises(InfraError, match="Nothing was deleted"):
        removal.remove_everything(context)
    assert removed == []


def test_everything_is_listed_before_the_question(
    context: Context, screen: FakeScreen, removed: list[str]
) -> None:
    screen.answers = ["dev1"]
    removal.remove_everything(context)
    assert "  - devices\n  - server" in screen.shown
    assert removed == ["server"]


def test_what_the_key_may_not_remove_is_said_and_the_rest_goes_on(
    context: Context, screen: FakeScreen, removed: list[str]
) -> None:
    screen.answers = ["dev1"]
    removal.remove_everything(context)
    assert any(line.startswith("missing: devices") for line in screen.shown)
    assert removed == ["server"]


def test_the_key_is_asked_for_before_anything_is_deleted(
    context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(_self: Context) -> object:
        raise KeychainError("not allowed")

    deleted: list[object] = []
    monkeypatch.setattr(Context, "api", refused)
    monkeypatch.setattr(removal, "read_item", lambda _service: "there")
    monkeypatch.setattr(removal, "find_stack", lambda *_arguments: object())
    monkeypatch.setattr(removal, "has_other_servers", lambda _context: False)
    monkeypatch.setattr(removal, "delete_stack", lambda *all_: deleted.append(all_))
    monkeypatch.setattr(servers, "delete", lambda *all_: deleted.append(all_))
    monkeypatch.setattr(watcher, "remove", deleted.append)
    monkeypatch.setattr(phone_list, "read", PhoneList)
    screen.answers = ["dev1"]
    with pytest.raises(KeychainError):
        removal.remove_everything(context)
    assert deleted == []
    assert screen.questions == []


@pytest.mark.parametrize("in_keychain", [None, "deleted at Tailscale"])
def test_without_a_working_key_the_rest_can_still_be_removed(
    context: Context, monkeypatch: pytest.MonkeyPatch, in_keychain: str | None
) -> None:
    def refused(_self: Context) -> object:
        raise KeyRefusedError("no longer accepted")

    monkeypatch.setattr(Context, "api", refused)
    monkeypatch.setattr(removal, "read_item", lambda _service: in_keychain)
    assert removal.devices_there(context) == []
    hint = removal.by_hand(context)
    assert "the devices dev1 and dev1-p1" in hint
    assert "the network rules" in hint


def test_with_a_working_key_the_list_leaves_out_what_is_already_gone(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(removal, "key_works", lambda _context: True)
    hint = removal.by_hand(context)
    assert "devices" not in hint
    assert "Claude" not in hint
    assert "If you set up dev1 again, leave the rest as it is" in hint


def test_the_config_files_are_kept(context: Context) -> None:
    removal.put_files_away(context)
    assert not context.files.server_path.exists()
    (kept,) = context.files.folder.glob("removed-dev1-*")
    assert {path.name for path in kept.iterdir()} == {
        "dev1.json",
        "dev1.tailnet.json",
    }


@pytest.mark.parametrize(
    ("other", "status", "found"),
    [
        ("sleipnr-dev2", "CREATE_COMPLETE", True),
        ("sleipnr-dev2", "DELETE_COMPLETE", False),
        ("something-else", "CREATE_COMPLETE", False),
    ],
)
def test_the_roles_stay_while_another_server_needs_them(
    context: Context,
    monkeypatch: pytest.MonkeyPatch,
    other: str,
    status: str,
    found: bool,
) -> None:
    rows = [
        {"StackName": "sleipnr-dev1", "StackStatus": "CREATE_COMPLETE"},
        {"StackName": other, "StackStatus": status},
    ]
    answer = json.dumps({"StackSummaries": rows})
    monkeypatch.setattr(Context, "admin", lambda _self: lambda _arguments: answer)
    assert removal.has_other_servers(context) is found


def test_the_server_goes_before_the_role_that_can_delete_it(context: Context) -> None:
    order = [item.what for item in removal.items(context)]
    server = next(i for i, what in enumerate(order) if what.startswith("THE SERVER"))
    roles = order.index("the two roles in AWS")
    assert server < roles < len(order) - 1
    assert order[-1].startswith("the config files")


def test_only_addresses_that_rex_has_are_forgotten(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    forgotten: list[str] = []
    monkeypatch.setattr(removal, "address_of", lambda _context, name: f"https://{name}")
    monkeypatch.setattr(rex, "knows_host", lambda _address: True)
    monkeypatch.setattr(rex, "forget_host", forgotten.append)
    removal.forget_in_rex(context)
    assert forgotten == ["https://p1"]


def test_without_tailscale_the_rest_can_still_be_removed(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_context: Context, _project: str) -> str:
        raise DeviceError("Tailscale is off.")

    monkeypatch.setattr(removal, "address_of", fail)
    assert removal.addresses_in_rex(context) == []
