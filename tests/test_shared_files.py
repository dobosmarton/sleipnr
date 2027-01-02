"""Offline tests of the step that shares files: the order of what it does, and its limits."""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, config_with, device, tailnet_with
from lib import common, servers
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.facts import Facts
from lib.file_sync import Result, State
from lib.screen import StoppedError
from lib.server_config import Server, Source
from lib.shared_list import shared_list
from lib.step import NotYetError
from lib.tailscale import Tailscale
from steps import shared_files
from steps.context import Context
from steps.shared_files import check_files, share_files

SAME = [Result(name="app", text="2 files are the same on both sides")]
SHARING = DEV1.model_copy(
    update={"sources": {"p1": [Source(place="/app", private_files=[".env"])]}}
)


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def context(tmp_path: Path, screen: FakeScreen) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(SHARING)
    files.save_tailnet(config_with(1))
    return Context(screen, files)


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> dict[str, State]:
    """Of the program in the background, by project."""
    state: dict[str, State] = {"p1": "absent"}
    monkeypatch.setattr(shared_files, "background", lambda _files, name: state[name])
    return state


@pytest.fixture
def did(state: dict[str, State], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the step did, in this order. Nothing real is reached."""
    did: list[str] = []

    def note[T](what: str, answer: T) -> Callable[..., T]:
        def noted(*_all: object) -> T:
            did.append(what)
            return answer

        return noted

    def start(_files: ConfigFiles, project: str) -> None:
        did.append("start")
        state[project] = "running"

    def stop(_files: ConfigFiles, project: str) -> None:
        did.append("stop")
        state[project] = "absent"

    def trust_only(tailscale: Tailscale, projects: list[str]) -> None:
        """As internal/mac/tailscale does it."""
        config = tailscale.files.tailnet()
        if projects != config.tested_file_accounts:
            did.append("rule")
            save_trusted(tailscale.files, projects)

    tailnet = tailnet_with(device("dev1", ["tag:server"]))
    monkeypatch.setattr(shared_files, "start_background", start)
    monkeypatch.setattr(shared_files, "stop_background", stop)
    monkeypatch.setattr(shared_files, "read_tailnet", lambda: tailnet)
    monkeypatch.setattr(servers, "share", note("list", None))
    monkeypatch.setattr(servers, "restart_tailscale", note("restart", None))
    monkeypatch.setattr(shared_files, "possible_misuse", note("test", []))
    monkeypatch.setattr(Tailscale, "trust", trust_only)
    monkeypatch.setattr(shared_files, "sync_now", note("sync", SAME))
    monkeypatch.setattr(shared_files, "compare_now", lambda *_all: SAME)
    return did


def facts_of(server: Server) -> set[str]:
    """What look.sh says about a server that has the newest list."""
    here = shared_list(server, "p1")
    lines = {"tailscale limited", f"shared p1 {sha256(here.encode()).hexdigest()}"}
    assert Facts(frozenset(lines)).shares("p1", here)
    return lines


def use_facts(monkeypatch: pytest.MonkeyPatch, lines: set[str]) -> None:
    monkeypatch.setattr(Context, "facts", lambda _self: Facts(frozenset(lines)))


def save_trusted(files: ConfigFiles, projects: list[str]) -> None:
    changed = files.tailnet().model_copy(update={"tested_file_accounts": projects})
    files.save_tailnet(changed)


def test_on_a_new_server_the_rule_comes_only_after_the_test(
    context: Context, did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_facts(monkeypatch, set())
    with pytest.raises(NotYetError):
        check_files(context)
    share_files(context)
    assert did == ["list", "restart", "test", "rule", "sync", "start"]
    use_facts(monkeypatch, facts_of(SHARING))
    assert check_files(context) == "app in p1: 2 files are the same on both sides"


def test_without_your_yes_the_rules_stay(
    context: Context,
    screen: FakeScreen,
    did: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_facts(monkeypatch, facts_of(SHARING))
    screen.says_yes = False
    with pytest.raises(StoppedError):
        share_files(context)
    assert did == []


def test_an_account_that_can_do_more_gets_no_rule(
    context: Context, did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_facts(monkeypatch, facts_of(SHARING))
    monkeypatch.setattr(shared_files, "possible_misuse", lambda *_all: ["tunnels"])
    with pytest.raises(InfraError, match="does not refuse this: tunnels"):
        share_files(context)
    assert did == []
    assert context.tailnet().tested_file_accounts == []


def test_a_server_without_the_limits_is_tested_again(
    context: Context, did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    save_trusted(context.files, ["p1"])
    use_facts(monkeypatch, facts_of(SHARING) - {"tailscale limited"})
    share_files(context)
    assert did == ["rule", "restart", "test", "rule", "sync", "start"]


def test_after_you_share_nothing_the_program_goes_and_the_server_knows(
    context: Context,
    did: list[str],
    state: dict[str, State],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    save_trusted(context.files, ["p1"])
    use_facts(monkeypatch, facts_of(SHARING))
    share_files(context)
    assert state == {"p1": "running"}
    did.clear()
    context.files.save_server(DEV1)
    with pytest.raises(NotYetError, match="newest choice"):
        check_files(context)
    share_files(context)
    assert did == ["list", "stop", "rule"]
    assert context.tailnet().tested_file_accounts == []
    assert state == {"p1": "absent"}


@pytest.mark.usefixtures("did")
def test_a_server_that_never_shared_anything_needs_nothing(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    context.files.save_server(DEV1)
    use_facts(monkeypatch, set())
    assert "nothing is shared" in check_files(context)


@pytest.mark.usefixtures("did")
def test_it_syncs_until_both_sides_are_the_same(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = [[Result(name="app", different=1, text="1 not yet")], SAME]
    monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0)
    monkeypatch.setattr(shared_files, "sync_now", lambda *_all: answers.pop(0))
    save_trusted(context.files, ["p1"])
    use_facts(monkeypatch, facts_of(SHARING))
    share_files(context)
    assert answers == []


@pytest.mark.usefixtures("did")
def test_a_program_with_older_code_is_not_done(
    context: Context, state: dict[str, State], monkeypatch: pytest.MonkeyPatch
) -> None:
    save_trusted(context.files, ["p1"])
    use_facts(monkeypatch, facts_of(SHARING))
    share_files(context)
    check_files(context)
    state["p1"] = "outdated"
    with pytest.raises(NotYetError, match="newest program"):
        check_files(context)
    share_files(context)
    check_files(context)


@pytest.mark.usefixtures("did")
def test_files_that_differ_are_not_done(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_trusted(context.files, ["p1"])
    use_facts(monkeypatch, facts_of(SHARING))
    share_files(context)
    differ = [Result(name="app", different=1, text="1 not yet")]
    monkeypatch.setattr(shared_files, "compare_now", lambda *_all: differ)
    with pytest.raises(NotYetError, match="Not all files"):
        check_files(context)
