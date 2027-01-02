"""Offline tests of removing a server. Nothing real is ever touched."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import CLIENT, DEV1, FakeDisks, FakeScreen, FakeTailscale, config_with
from lib import file_sync, rex, servers, wake_service
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.devices import DeviceError
from lib.disk_copies import DiskCopy
from lib.mac_program import MacProgramError
from lib.tailscale import NotAllowedError
from steps import cloud, removal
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
    monkeypatch.setattr(removal, "items", lambda _context, _kept: items)
    return removed


@pytest.fixture(autouse=True)
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cloud, "is_signed_in", lambda _aws: True)


@pytest.fixture(autouse=True)
def tailscale(context: Context) -> FakeTailscale:
    """Without a key yet."""
    context.tailscale = FakeTailscale(
        context.files, has_key=False, look_at_key={"state": "missing", "lacks": []}
    )
    return context.tailscale


@pytest.fixture(autouse=True)
def nothing_unsaved(monkeypatch: pytest.MonkeyPatch) -> None:
    def look(context: Context) -> None:
        context.screen.say("the last look")

    monkeypatch.setattr(removal, "take_a_last_look", look)


@pytest.fixture(autouse=True)
def aws(monkeypatch: pytest.MonkeyPatch) -> FakeDisks:
    """With no copy of the disk yet."""
    aws = FakeDisks(datetime(2026, 12, 31, tzinfo=UTC))
    monkeypatch.setattr(Context, "admin", lambda _self: aws)
    return aws


@pytest.mark.parametrize("typed", ["", "y", "yes", "DEV1", "dev2"])
def test_only_the_exact_name_deletes(
    context: Context, screen: FakeScreen, removed: list[str], typed: str
) -> None:
    screen.answers = [typed]
    with pytest.raises(InfraError, match="nothing was deleted"):
        removal.remove_everything(context)
    assert removed == []


def test_everything_is_listed_before_the_question(
    context: Context, screen: FakeScreen, removed: list[str]
) -> None:
    screen.answers = ["dev1"]
    removal.remove_everything(context)
    assert screen.shown[0] == "the last look"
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
    context: Context,
    screen: FakeScreen,
    tailscale: FakeTailscale,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deleted: list[object] = []
    tailscale.answers = {"has_key": True, "look_at_key": InfraError("not allowed")}
    monkeypatch.setattr(removal, "has_stack", lambda *_arguments: True)
    monkeypatch.setattr(removal, "has_other_servers", lambda _context: False)
    monkeypatch.setattr(removal, "delete_stack", lambda *all_: deleted.append(all_))
    monkeypatch.setattr(servers, "delete", lambda *all_: deleted.append(all_))
    monkeypatch.setattr(file_sync, "background", lambda *_all: "running")
    monkeypatch.setattr(file_sync, "stop_background", lambda *a: deleted.append(a))
    monkeypatch.setattr(wake_service, "remains", lambda _files: True)
    monkeypatch.setattr(wake_service, "remove", deleted.append)
    screen.answers = ["dev1"]
    with pytest.raises(MacProgramError, match="not allowed"):
        removal.remove_everything(context)
    assert deleted == []
    assert screen.questions == []
    assert {*tailscale.did} <= {"has key", "look at key"}


@pytest.mark.parametrize("state", ["missing", "refused"])
def test_without_a_working_key_the_rest_can_still_be_removed(
    context: Context, tailscale: FakeTailscale, state: str
) -> None:
    tailscale.answers["look_at_key"] = {"state": state, "lacks": []}
    assert removal.devices_there(context) == []
    hint = removal.by_hand(context, None)
    assert "the devices dev1 and dev1-p1" in hint
    assert "the network rules" in hint


def test_with_a_working_key_the_list_leaves_out_what_is_already_gone(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(removal, "key_works", lambda _context: True)
    hint = removal.by_hand(context, None)
    assert "devices" not in hint
    assert "Claude" not in hint
    assert "If you set up dev1 again, leave the rest as it is" in hint


def test_the_devices_go_then_the_rules_and_the_key_last(
    context: Context, tailscale: FakeTailscale
) -> None:
    tailscale.answers = {
        "has_key": True,
        "look_at_key": {"state": "works", "lacks": []},
        "find_devices": ["dev1"],
    }
    found = [item for item in removal.around_it(context) if item.is_there()]
    tailscale.asked.clear()
    for item in found[:-1]:
        item.remove()
    assert tailscale.asked == [
        {"do": "remove devices", "names": ["dev1", "dev1-p1"]},
        {"do": "close"},
        {"do": "delete key"},
    ]


def test_the_keys_on_github_are_only_yours_to_delete(context: Context) -> None:
    assert "GitHub" not in removal.by_hand(context, None)
    server = context.server().model_copy(update={"github": {"p1": CLIENT}})
    context.files.save_server(server)
    assert "signed in as ann-client" in removal.by_hand(context, None)


class TestCopiesOfTheDisk:
    @staticmethod
    def remove_disks(context: Context, screen: FakeScreen) -> None:
        """Everything around the server is gone already."""
        real = removal.items

        def only_disks(context: Context, kept: DiskCopy | None) -> list[Item]:
            words = ("SERVER", "COPIES", "copies")
            found = real(context, kept)
            return [one for one in found if any(word in one.what for word in words)]

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(removal, "items", only_disks)
            screen.answers = ["dev1"]
            removal.remove_everything(context)

    def test_without_an_answer_they_all_go_after_the_server(
        self, context: Context, screen: FakeScreen, aws: FakeDisks
    ) -> None:
        aws.add("night-1", 1)
        aws.add("night-of-an-earlier-server", 9, instance_id="i-0")
        aws.add("night-of-another-client", 1, sleipnr="dev2")
        screen.says_yes = False
        self.remove_disks(context, screen)
        assert aws.done == [
            "delete copies-dev1",
            "delete sleipnr-dev1",
            "delete night-1",
            "delete night-of-an-earlier-server",
        ]
        assert any("ALL COPIES OF ITS DISK" in line for line in screen.shown)

    def test_the_newest_finished_one_can_stay(
        self, context: Context, screen: FakeScreen, aws: FakeDisks
    ) -> None:
        aws.add("night-0", 0, "pending")
        aws.add("night-1", 1)
        aws.add("night-2", 2)
        self.remove_disks(context, screen)
        assert [*aws.copies] == ["night-1"]
        assert "also its keys" in screen.questions[0]
        assert "delete-snapshot --snapshot-id night-1 --region" in screen.shown[-1]

    def test_without_a_copy_nobody_is_asked(
        self, context: Context, screen: FakeScreen
    ) -> None:
        self.remove_disks(context, screen)
        assert len(screen.questions) == 1
        assert not any("COPIES" in line for line in screen.shown)


def test_the_config_files_are_kept(context: Context) -> None:
    kept_version = context.files.shared_folder / "p1/app/old versions/list"
    kept_version.parent.mkdir(parents=True)
    kept_version.write_text("old")
    removal.put_files_away(context)
    assert not context.files.server_path.exists()
    (kept,) = context.files.folder.glob("removed-dev1-*")
    assert {path.name for path in kept.iterdir()} == {
        "dev1.json",
        "dev1.tailnet.json",
        "dev1",
    }
    assert (kept / "dev1/p1/app/old versions/list").read_text() == "old"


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


def test_each_project_s_sync_ends_also_if_it_shares_nothing_now(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    two = context.server().model_copy(update={"projects": ["p1", "p2"]})
    context.files.save_server(two)
    states = {"p1": "absent", "p2": "outdated"}
    stopped: list[str] = []
    monkeypatch.setattr(file_sync, "background", lambda _files, name: states[name])
    monkeypatch.setattr(
        file_sync, "stop_background", lambda _files, name: stopped.append(name)
    )
    assert removal.has_background_syncs(context)
    removal.remove_background_syncs(context)
    assert stopped == ["p1", "p2"]
    states["p2"] = "absent"
    assert not removal.has_background_syncs(context)


def test_the_server_goes_before_the_role_that_can_delete_it(context: Context) -> None:
    order = [item.what for item in removal.items(context, None)]
    assert order[0].startswith("what wakes the server")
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
