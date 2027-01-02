"""Offline tests of the steps: what counts as done, and what needs your yes."""

import json
import subprocess
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from time import sleep
from typing import get_args

import pytest
from fakes import (
    DEV1,
    LINK,
    FakeAws,
    FakeScreen,
    FakeTailscale,
    config_with,
    device,
    tailnet_with,
)
from lib import common, facts, rex, servers, wake_service
from lib.aws import Aws, AwsError
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.devices import Device, DeviceError, Tailnet
from lib.facts import Facts, FactsError
from lib.mac_program import MacProgramError
from lib.screen import StoppedError
from lib.step import NotYetError, WaitingError
from lib.wake_service import Missing
from steps import apps, cloud, mac, machine, network, waking
from steps import context as context_module
from steps.context import OLD_SIGN_IN, AsleepError, Context


@pytest.fixture
def context(tmp_path: Path) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    return Context(FakeScreen(), files)


@pytest.fixture
def tailscale(context: Context) -> FakeTailscale:
    context.tailscale = FakeTailscale(context.files)
    return context.tailscale


@pytest.fixture
def screen(context: Context) -> FakeScreen:
    assert isinstance(context.screen, FakeScreen)
    return context.screen


type UseAws = Callable[[Callable[[Sequence[str]], str]], None]


@pytest.fixture
def use_aws(monkeypatch: pytest.MonkeyPatch) -> UseAws:
    def use(aws: Callable[[Sequence[str]], str]) -> None:
        monkeypatch.setattr(Context, "aws", lambda _self: aws)
        monkeypatch.setattr(Context, "admin", lambda _self: aws)

    return use


def use_tailnet(monkeypatch: pytest.MonkeyPatch, tailnet: Tailnet) -> None:
    for module in (network, machine, apps, servers, facts, context_module):
        monkeypatch.setattr(module, "read_tailnet", lambda: tailnet)


class TestThisMac:
    def test_missing_tools_are_named_and_need_your_yes(
        self,
        context: Context,
        screen: FakeScreen,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ran: list[Sequence[str]] = []
        gone = mac.Tool("Something", "no-such-program", ("something",))
        monkeypatch.setattr(mac, "TOOLS", (gone,))
        monkeypatch.setattr("shutil.which", {"brew": "/brew"}.get)
        monkeypatch.setattr(mac, "run_in_terminal", ran.append)
        with pytest.raises(NotYetError, match="Something"):
            mac.check_tools()
        screen.says_yes = False
        with pytest.raises(StoppedError):
            mac.install_tools(context)
        assert ran == []

    def test_pressing_enter_everywhere_gives_a_working_config(
        self, context: Context
    ) -> None:
        context.files.server_path.unlink()
        with pytest.raises(NotYetError):
            mac.check_answers(context)
        mac.ask_questions(context)
        server = context.files.server()
        assert (server.projects, server.instance_type) == (["p1"], "t4g.large")
        assert (server.admin_profile, server.profile) == ("sleipnr", "sleipnr-deploy")

    def test_the_answers_are_used(self, context: Context, screen: FakeScreen) -> None:
        screen.answers = ["2", "none", "none", "small", "eu-west-1", "client"]
        mac.ask_questions(context)
        server = context.files.server()
        assert server.projects == ["p1", "p2"]
        assert (server.region, server.profile) == ("eu-west-1", "client-deploy")


class TestAws:
    def test_the_free_plan_is_not_enough(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(cloud, "is_signed_in", lambda _aws: True)
        monkeypatch.setattr(cloud, "is_on_free_plan", lambda _aws: True)
        with pytest.raises(NotYetError, match="free plan"):
            cloud.check_sign_in(context)

    @pytest.mark.parametrize("error", [AwsError, MacProgramError])
    def test_an_old_sign_in_is_renewed_once(
        self,
        context: Context,
        monkeypatch: pytest.MonkeyPatch,
        error: type[InfraError],
    ) -> None:
        signed_in: list[object] = []
        monkeypatch.setattr("steps.context.sign_in", signed_in.append)

        def deploy() -> None:
            if not signed_in:
                raise error(f"The {OLD_SIGN_IN}")

        context.with_new_sign_in(deploy)
        assert len(signed_in) == 1

    def test_any_other_error_is_passed_on(self, context: Context) -> None:
        def deploy() -> None:
            raise AwsError("not allowed")

        with pytest.raises(AwsError, match="not allowed"):
            context.with_new_sign_in(deploy)


class TestServer:
    def test_an_older_server_counts_as_done_and_is_never_changed(
        self, context: Context, use_aws: UseAws, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        aws = FakeAws()
        use_aws(aws)
        monkeypatch.setattr(machine, "matches_code", lambda *_arguments: False)
        assert "The code has changed since" in machine.check_server(context)
        machine.create_server(context)
        assert "deploy" not in aws.asked

    def test_creating_shows_the_price_and_needs_your_yes(
        self,
        context: Context,
        screen: FakeScreen,
        tailscale: FakeTailscale,
        use_aws: UseAws,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        aws = FakeAws(exists=False, replacement="False")
        use_aws(aws)
        monkeypatch.setattr(machine, "describe_price", lambda *_arguments: "a lot.")
        with pytest.raises(NotYetError, match="doesn't exist"):
            machine.check_server(context)
        screen.says_yes = False
        with pytest.raises(StoppedError):
            machine.create_server(context)
        assert "dev1 costs a lot." in screen.shown
        assert "deploy" not in aws.asked
        assert tailscale.asked == []
        screen.says_yes = True
        machine.create_server(context)
        assert "deploy" in aws.asked
        assert tailscale.asked == [{"do": "trust", "projects": []}]

    @pytest.mark.usefixtures("tailscale")
    def test_the_newest_image_is_looked_up_once_and_kept(
        self, context: Context, use_aws: UseAws, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        image = "ami-0123456789abcdef0"
        fake = FakeAws(exists=False, replacement="False")

        def aws(arguments: Sequence[str]) -> str:
            if arguments[0] == "ssm":
                return json.dumps({"Parameter": {"Value": image}})
            return fake(arguments)

        use_aws(aws)
        monkeypatch.setattr(machine, "describe_price", lambda *_arguments: "")
        context.files.save_server(DEV1.model_copy(update={"image": None}))
        machine.create_server(context)
        assert context.files.server().image == image


class TestSoftware:
    @pytest.mark.parametrize(
        ("on_the_server", "answer"),
        [
            (frozenset({"claude p1"}), "Not all software is installed"),
            (frozenset({"setup of-last-week"}), "still has an older setup"),
        ],
    )
    def test_a_new_server_and_an_older_setup_are_not_mixed_up(
        self,
        context: Context,
        monkeypatch: pytest.MonkeyPatch,
        on_the_server: frozenset[str],
        answer: str,
    ) -> None:
        monkeypatch.setattr(Context, "facts", lambda _self: Facts(on_the_server))
        with pytest.raises(NotYetError, match=answer):
            machine.check_software(context)

    def test_the_newest_setup_is_done(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        newest = Facts(frozenset({f"setup {servers.setup_id(DEV1)}"}))
        monkeypatch.setattr(Context, "facts", lambda _self: newest)
        assert "Claude Code" in machine.check_software(context)


class TestJoining:
    def test_a_sleeping_server_has_joined(
        self, context: Context, use_aws: UseAws, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        use_aws(FakeAws())
        asleep = tailnet_with(device("dev1", ["tag:server"], online=False))
        use_tailnet(monkeypatch, asleep)
        monkeypatch.setattr(servers, "is_running", lambda *_arguments: False)
        assert "is in your tailnet" in machine.check_joined(context)
        monkeypatch.setattr(servers, "is_running", lambda *_arguments: True)
        with pytest.raises(NotYetError):
            machine.check_joined(context)

    def test_a_project_needs_the_address_it_really_has(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        use_tailnet(monkeypatch, tailnet_with(device("dev1-p1", [])))
        with pytest.raises(NotYetError, match="rules don't know p1"):
            machine.check_projects(context)
        config = context.files.tailnet()
        projects = {"p1": "100.64.0.9"}
        context.files.save_tailnet(config.model_copy(update={"projects": projects}))
        assert machine.check_projects(context) == "p1"

    def test_connecting_saves_the_address_and_updates_the_rules(
        self,
        context: Context,
        tailscale: FakeTailscale,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def connect(
            _server: object, project: str, approve: Callable[[], None]
        ) -> Device:
            approve()
            return device(f"dev1-{project}", [])

        tailscale.answers = {"expect_project": [], "approve_newcomer": True}
        monkeypatch.setattr(servers, "connect_project", connect)
        machine.connect_projects(context)
        assert context.files.tailnet().projects["p1"] == "100.64.0.9"
        assert tailscale.asked == [
            {"do": "expect project", "device": "dev1-p1"},
            {"do": "approve newcomer"},
            {"do": "update"},
        ]

    @pytest.mark.parametrize("yours", [True, False])
    def test_an_earlier_sign_in_needs_your_yes(
        self,
        context: Context,
        screen: FakeScreen,
        tailscale: FakeTailscale,
        use_aws: UseAws,
        monkeypatch: pytest.MonkeyPatch,
        yours: bool,
    ) -> None:
        use_aws(FakeAws())
        use_tailnet(monkeypatch, tailnet_with(device("dev1", ["tag:server"])))
        joined: list[bool] = []
        monkeypatch.setattr(servers, "join", lambda *_all: joined.append(True))
        since = "2 January, 09:05 UTC"
        tailscale.answers = {
            "expect_server": [{"id": "old", "name": "dev1", "since": since}]
        }
        screen.says_yes = yours
        machine.join(context)
        assert f"since {since}. Did you sign it in?" in screen.questions[0]
        assert ("approve earlier" in tailscale.did) is yours
        assert joined == ([] if yours else [True])


class TestNetwork:
    def test_without_tailscale_there_is_something_to_do(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def off() -> Tailnet:
            raise DeviceError("off")

        monkeypatch.setattr(network, "read_tailnet", off)
        with pytest.raises(NotYetError, match="isn't connected"):
            network.check_devices(context)

    @pytest.mark.parametrize(
        ("key", "reason"),
        [
            ({"state": "missing", "lacks": []}, "no key"),
            ({"state": "refused", "lacks": []}, "no longer accepts"),
            ({"state": "works", "lacks": ["dns", "devices:core"]}, "dns, devices:core"),
        ],
    )
    def test_a_key_that_does_not_do_must_be_replaced(
        self, context: Context, tailscale: FakeTailscale, key: object, reason: str
    ) -> None:
        tailscale.answers = {"look_at_key": key}
        with pytest.raises(NotYetError, match=reason):
            network.check_key(context)
        with pytest.raises(WaitingError, match="after the Tailscale key"):
            network.check_rules(context)

    def test_a_keychain_that_does_not_open_is_not_a_missing_key(
        self, context: Context, tailscale: FakeTailscale
    ) -> None:
        """Setup would make another key if this was a NotYetError."""
        tailscale.answers = {"look_at_key": InfraError("the Keychain did not open")}
        with pytest.raises(MacProgramError, match="did not open"):
            network.check_key(context)

    def test_the_rules_are_replaced_only_after_you_saw_the_changes(
        self, context: Context, screen: FakeScreen, tailscale: FakeTailscale
    ) -> None:
        tailscale.answers = {"plan": ["- old", "+ new"], "names_are_on": False}
        screen.says_yes = False
        with pytest.raises(StoppedError):
            network.apply_rules(context)
        assert (screen.shown, tailscale.did) == (["- old\n+ new"], ["plan"])
        screen.says_yes = True
        network.apply_rules(context)
        assert tailscale.did[1:] == ["plan", "apply", "names are on", "turn on names"]

    @pytest.mark.parametrize(
        ("names", "changes", "reason"),
        [(False, [], "MagicDNS"), (True, ["+ new"], "other rules")],
    )
    def test_rules_and_names_must_both_be_there(
        self,
        context: Context,
        tailscale: FakeTailscale,
        names: bool,
        changes: list[str],
        reason: str,
    ) -> None:
        works = {"state": "works", "lacks": []}
        tailscale.answers = {
            "look_at_key": works,
            "names_are_on": names,
            "plan": changes,
        }
        with pytest.raises(NotYetError, match=reason):
            network.check_rules(context)
        tailscale.answers |= {"names_are_on": True, "plan": []}
        assert "only your Mac" in network.check_rules(context)


class TestClaude:
    def test_a_terminal_that_keeps_its_output_is_refused(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(apps, "recorded_by", lambda: "a Rex terminal")
        opened: list[object] = []
        monkeypatch.setattr(apps, "open_terminal", lambda *_all: opened.append(1))
        with pytest.raises(InfraError, match="normal terminal"):
            apps.sign_in_claude(context)
        assert opened == []

    def test_every_project_needs_its_own_token(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        both = DEV1.model_copy(update={"projects": ["p1", "p2"]})
        context.files.save_server(both)
        found = Facts(frozenset({"claude p1"}))
        monkeypatch.setattr(Context, "facts", lambda _self: found)
        with pytest.raises(NotYetError, match="p2"):
            apps.check_claude(context)


@dataclass(slots=True)
class FakeRex:
    """Remote Control goes off as soon as you were asked to turn it off."""

    screen: FakeScreen
    remote_control: bool = False
    # What is in the Mac app's own list. You add to it as soon as you were asked to.
    hosts: list[str] = field(default_factory=list)
    windows: int = 0

    @contextmanager
    def add_host_window(self) -> Iterator[None]:
        self.windows += 1
        yield

    def answers(self, _address: str) -> bool:
        return True

    def is_connected(self, platform: str, address: str | None = None) -> bool:
        if platform == "ios" or address is None:
            return True
        asked = any(address in text for text in self.screen.shown)
        return asked or address in self.hosts

    def refuses_actions(self, _platform: str, _address: str | None = None) -> bool:
        asked = any("Remote Control off" in text for text in self.screen.shown)
        return asked or not self.remote_control


@pytest.fixture
def app(screen: FakeScreen, monkeypatch: pytest.MonkeyPatch) -> FakeRex:
    fake = FakeRex(screen)
    for name in ("answers", "is_connected", "refuses_actions", "add_host_window"):
        monkeypatch.setattr(rex, name, getattr(fake, name))
    monkeypatch.setattr(rex, "show_pairing_code", lambda _address: None)
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_options: None)
    monkeypatch.setattr(apps, "CONNECTS_WITHIN_MINUTES", 0.001)
    monkeypatch.setattr("lib.common.LOOK_EVERY_SECONDS", 0.01)
    dev1 = device("dev1", ["tag:server"])
    use_tailnet(monkeypatch, tailnet_with(dev1, device("dev1-p1", [])))
    return fake


class TestRex:
    def test_you_add_a_project_that_the_mac_app_does_not_have(
        self, context: Context, screen: FakeScreen, app: FakeRex
    ) -> None:
        apps.connect_mac_app(context)
        assert ["Add Remote Host" in text for text in screen.shown] == [True]
        assert app.windows == 1
        assert apps.check_mac_app(context) == "is connected to p1"

    def test_a_project_that_the_mac_app_has_needs_nothing_from_you(
        self, context: Context, screen: FakeScreen, app: FakeRex
    ) -> None:
        app.hosts = ["https://dev1-p1.example.ts.net"]
        apps.connect_mac_app(context)
        assert screen.shown == []
        assert app.windows == 0

    @pytest.mark.usefixtures("app")
    def test_a_project_that_does_not_answer_is_not_blamed_on_the_app(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(rex, "answers", lambda _address: False)
        with pytest.raises(NotYetError, match="p1 doesn't answer"):
            apps.check_mac_app(context)

    def test_remote_control_is_asked_for_only_if_it_is_on(
        self, context: Context, screen: FakeScreen, app: FakeRex
    ) -> None:
        app.remote_control = True
        app.hosts = ["https://dev1-p1.example.ts.net"]
        with pytest.raises(NotYetError, match="Remote Control is on"):
            apps.check_mac_app(context)
        apps.connect_mac_app(context)
        assert ["Client Info" in text for text in screen.shown] == [True]
        assert apps.check_mac_app(context) == "is connected to p1"

    def test_the_iphone_is_tested_the_same_way(
        self,
        context: Context,
        screen: FakeScreen,
        app: FakeRex,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app.remote_control = True
        monkeypatch.setattr(Context, "facts", lambda _self: Facts(frozenset()))
        apps.connect_phone_app(context)
        scan, turn_off = screen.shown
        assert "Scan the code" in scan
        assert "on the iPhone" in turn_off

    def test_the_app_must_know_the_full_address(
        self, context: Context, app: FakeRex
    ) -> None:
        app.hosts = ["https://dev1-p1"]
        with pytest.raises(NotYetError, match="isn't connected to p1"):
            apps.check_mac_app(context)


class TestWaking:
    @pytest.fixture
    def did(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """What the steps did, in this order. Nothing real is reached."""
        did: list[str] = []
        for name in ("apply", "watch", "prepare_phone"):
            note = partial(lambda name, _files: did.append(name), name)
            monkeypatch.setattr(wake_service, name, note)
        monkeypatch.setattr(Context, "renew_sign_in", lambda _self: did.append("renew"))
        monkeypatch.setattr(common, "LOOK_EVERY_SECONDS", 0)
        return did

    @staticmethod
    def misses(monkeypatch: pytest.MonkeyPatch, *each_time: Missing) -> None:
        answers = iter(each_time)
        for name in ("missing_on_mac", "missing_on_phone", "missing_call"):
            monkeypatch.setattr(wake_service, name, lambda _files: next(answers))

    def test_everything_that_can_be_missing_has_words(self) -> None:
        assert {"nothing", *waking.IN_WORDS} == {*get_args(Missing.__value__)}

    @pytest.mark.parametrize(
        "check", [waking.check_mac, waking.check_shortcut, waking.check_automation]
    )
    def test_only_nothing_is_done(
        self,
        context: Context,
        did: list[str],
        monkeypatch: pytest.MonkeyPatch,
        check: Callable[[Context], str],
    ) -> None:
        self.misses(monkeypatch, "nothing", "call", "function")
        assert "dev1" in check(context)
        with pytest.raises(NotYetError, match="30 days"):
            check(context)
        # The steps about the iPhone wait for the one about the Mac.
        with pytest.raises(NotYetError if check is waking.check_mac else WaitingError):
            check(context)
        # Others may ask AWS at the same time.
        assert {*did} == (set() if check is waking.check_shortcut else {"renew"})

    def test_the_function_comes_before_the_program_that_calls_it(
        self, context: Context, did: list[str]
    ) -> None:
        waking.set_up_mac(context)
        assert did == ["apply", "watch"]

    def test_a_shortcut_that_is_there_needs_nothing_from_you(
        self,
        context: Context,
        screen: FakeScreen,
        did: list[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self.misses(monkeypatch, "nothing")
        waking.add_shortcut(context)
        assert (did, screen.shown) == (["prepare_phone"], [])

    @pytest.mark.usefixtures("did")
    def test_it_waits_until_you_added_the_shortcut(
        self, context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.misses(monkeypatch, "shortcut", "shortcut", "nothing")
        waking.add_shortcut(context)
        assert ["Click Add Shortcut" in text for text in screen.shown] == [True]

    @pytest.mark.usefixtures("did")
    def test_you_are_warned_that_the_iphone_shows_the_secrets(
        self, context: Context, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.misses(monkeypatch, "call", "nothing")
        waking.explain_automation(context)
        assert "never share a picture" in " ".join(screen.shown)


class TestOldSignIn:
    def test_it_is_renewed_once_before_others_use_it(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        renewed: list[bool] = []

        def renew(_aws: Aws, _arguments: Sequence[str]) -> str:
            sleep(0.05)
            renewed.append(True)
            raise AwsError("A sign-in that doesn't work is for the check to report.")

        def use(_number: int) -> int:
            context.aws()
            return len(renewed)

        monkeypatch.setattr(Aws, "__call__", renew)
        with ThreadPoolExecutor() as pool:
            assert list(pool.map(use, range(5))) == [1] * 5


class TestLookingInside:
    def test_a_sleeping_server_is_not_called_missing(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        asleep = tailnet_with(device("dev1", ["tag:server"], online=False))
        use_tailnet(monkeypatch, asleep)
        with pytest.raises(AsleepError, match="asleep"):
            context.facts()

    def test_only_setup_opens_the_page_when_tailscale_asks(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def server_answers(
            _device: Device,
            _script: str,
            _arguments: Sequence[str],
            show: Callable[[str], None],
            sign_in: Callable[[str], None],
        ) -> bool:
            sign_in(LINK)
            show("claude p1\n")
            return True

        use_tailnet(monkeypatch, tailnet_with(device("dev1", ["tag:server"])))
        monkeypatch.setattr(facts, "run_on_server", server_answers)
        with pytest.raises(FactsError, match="once a day"):
            context.facts()

        opened: list[str] = []
        in_setup = Context(context.screen, context.files, confirm=opened.append)
        assert in_setup.facts().has_claude("p1")
        assert opened == [LINK]

    def test_what_comes_later_says_what_it_waits_for(self, context: Context) -> None:
        context.files.tailnet_path.unlink()
        with pytest.raises(WaitingError, match="after your devices"):
            network.check_rules(context)
