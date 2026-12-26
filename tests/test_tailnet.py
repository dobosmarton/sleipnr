"""Offline tests. No test reaches Tailscale or the Keychain."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import tailnet
from hypothesis import given
from hypothesis import strategies as st
from lib.common import ConfigError
from lib.keychain import KeychainError
from pydantic import SecretStr
from tailnet import (
    ApiError,
    Config,
    Policy,
    Request,
    Response,
    Tailnet,
    apply_plan,
    build_policy,
    load_config,
    make_plan,
)

EXAMPLE = Path(__file__).parent.parent / "infra" / "tailnet.example.json"
OPEN_TO_ALL = {"grants": [{"src": ["*"], "dst": ["*"], "ip": ["*"]}]}


def config_with(count: int) -> Config:
    """A config with this many projects on the tailnet, and one that is not on it yet."""
    projects = {f"p{n}": f"100.64.1.{n}" for n in range(1, count + 1)}
    return Config(
        keychain="test",
        login="you@example.com",
        mac="100.64.0.1",
        phone="100.64.0.2",
        projects={**projects, f"p{count + 1}": ""},
    )


def is_allowed(policy: Policy, source: str, target: str) -> bool:
    """A small model of Tailscale's rules: whatever no grant lists is blocked."""
    device, port = target.rsplit(":", 1)
    return any(
        source in grant["src"]
        and device in grant["dst"]
        and f"tcp:{port}" in grant["ip"]
        for grant in policy["grants"]
    )


def own_tests_pass(policy: Policy) -> bool:
    return all(
        all(is_allowed(policy, test["src"], to) for to in test.get("accept", []))
        and not any(is_allowed(policy, test["src"], to) for to in test.get("deny", []))
        for test in policy["tests"]
    )


@dataclass(slots=True)
class FakeTailscale:
    policy: object = field(default_factory=lambda: OPEN_TO_ALL)
    approval: bool = False
    etag: str | None = '"v1"'
    rejection: str = ""
    changed_by_someone: bool = False
    ignores_writes: bool = False
    writes: list[tuple[str, str]] = field(default_factory=list)

    def send(self, request: Request) -> Response:
        assert request.headers["Authorization"] == "Bearer test-token"
        resource = request.path.removeprefix("/api/v2/tailnet/-/")
        match request.method, resource:
            case "GET", "acl":
                return Response(200, json.dumps(self.policy), self.etag)
            case "GET", "settings":
                settings = {"devicesApprovalOn": self.approval, "other": 1}
                return Response(200, json.dumps(settings))
            case "POST", "acl/validate":
                return Response(200, self.rejection)
            case "POST", "acl" if self.changed_by_someone:
                return Response(412, "{}")
        assert request.body is not None
        self.writes.append((request.method, resource))
        if not self.ignores_writes:
            self._store(request, json.loads(request.body))
        return Response(200, "{}")

    def _store(self, request: Request, body: dict[str, object]) -> None:
        if request.method == "PATCH":
            self.approval = body == {"devicesApprovalOn": True}
            return
        assert request.headers["If-Match"] == self.etag
        self.policy = body

    def tailnet(self) -> Tailnet:
        return Tailnet(self.send, SecretStr("test-token"))


class TestPolicy:
    @given(count=st.integers(min_value=0, max_value=12))
    def test_own_tests_pass(self, count: int) -> None:
        assert own_tests_pass(build_policy(config_with(count)))

    @given(count=st.integers(min_value=0, max_value=12))
    def test_only_the_mac_and_phone_start_connections(self, count: int) -> None:
        grants = build_policy(config_with(count))["grants"]
        assert {source for grant in grants for source in grant["src"]} <= {
            "mac",
            "phone",
        }

    @given(count=st.integers(min_value=2, max_value=12), data=st.data())
    def test_a_rule_between_two_projects_is_caught(
        self, count: int, data: st.DataObject
    ) -> None:
        names = st.sampled_from([f"p{n}" for n in range(1, count + 1)])
        source, target = data.draw(st.lists(names, min_size=2, max_size=2, unique=True))
        policy = build_policy(config_with(count))
        policy["grants"].append({"src": [source], "dst": [target], "ip": ["tcp:443"]})
        assert not own_tests_pass(policy)

    @pytest.mark.parametrize("target", ["mac:22", "phone:443", "p1:443"])
    def test_a_rule_from_the_server_is_caught(self, target: str) -> None:
        device, port = target.split(":")
        policy = build_policy(config_with(1))
        policy["grants"].append(
            {"src": ["tag:server"], "dst": [device], "ip": [f"tcp:{port}"]}
        )
        assert not own_tests_pass(policy)

    def test_a_project_without_an_address_gets_an_account_but_no_access(self) -> None:
        policy = build_policy(config_with(0))
        assert policy["ssh"][0]["users"] == ["ubuntu", "p1"]
        assert set(policy["hosts"]) == {"mac", "phone"}
        assert [grant["dst"] for grant in policy["grants"]] == [["tag:server"]]


class TestConfig:
    def test_the_example_is_valid(self) -> None:
        assert load_config(EXAMPLE).projects == {"p1": "", "p2": ""}

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"mac": "192.168.1.5"}, "not a Tailscale address"),
            ({"mac": "100.200.0.1"}, "not a Tailscale address"),
            ({"mac": ""}, "mac"),
            ({"mac": "100.64.0.2"}, "same address"),
            ({"projects": {"p1": "100.64.0.1"}}, "same address"),
            ({"projects": {"my-client": ""}}, "my-client"),
            ({"projects": {"p0": ""}}, "p0"),
            ({"extra": 1}, "extra"),
        ],
    )
    def test_a_wrong_value_is_refused(
        self, tmp_path: Path, change: dict[str, object], message: str
    ) -> None:
        path = tmp_path / "tailnet.json"
        path.write_text(json.dumps({**json.loads(EXAMPLE.read_text()), **change}))
        with pytest.raises(ConfigError, match=message):
            load_config(path)

    def test_broken_json_and_a_missing_file_are_refused(self, tmp_path: Path) -> None:
        path = tmp_path / "tailnet.json"
        with pytest.raises(ConfigError, match="Cannot read"):
            load_config(path)
        path.write_text("{")
        with pytest.raises(ConfigError, match="not valid"):
            load_config(path)


class TestPlanAndApply:
    policy = build_policy(config_with(2))

    def test_plan_shows_both_changes_and_writes_nothing(self) -> None:
        fake = FakeTailscale()
        changes = "\n".join(make_plan(fake.tailnet(), self.policy).changes)
        assert '"*"' in changes
        assert "devicesApprovalOn" in changes
        assert fake.writes == []

    def test_apply_turns_on_approval_before_it_writes_the_rules(self) -> None:
        fake = FakeTailscale()
        apply_plan(fake.tailnet(), make_plan(fake.tailnet(), self.policy))
        assert fake.writes == [("PATCH", "settings"), ("POST", "acl")]
        assert make_plan(fake.tailnet(), self.policy).changes == ()

    @pytest.mark.parametrize(
        ("fake", "message"),
        [
            (FakeTailscale(rejection='{"message":"test(s) failed"}'), "check of the"),
            (FakeTailscale(etag=None), "no version"),
        ],
        ids=["failed check", "no version"],
    )
    def test_nothing_is_written_when_it_is_not_safe(
        self, fake: FakeTailscale, message: str
    ) -> None:
        with pytest.raises(ApiError, match=message):
            apply_plan(fake.tailnet(), make_plan(fake.tailnet(), self.policy))
        assert fake.writes == []

    def test_rules_changed_by_someone_else_are_kept(self) -> None:
        fake = FakeTailscale(changed_by_someone=True)
        with pytest.raises(ApiError, match="changed since"):
            apply_plan(fake.tailnet(), make_plan(fake.tailnet(), self.policy))
        assert fake.policy == OPEN_TO_ALL

    def test_a_write_that_did_not_stick_is_reported(self) -> None:
        fake = FakeTailscale(ignores_writes=True)
        with pytest.raises(ApiError, match="still differs"):
            apply_plan(fake.tailnet(), make_plan(fake.tailnet(), self.policy))


def fake_keychain(attributes: str) -> Callable[..., str]:
    return lambda _service, *options: "test-secret\n" if options else attributes


class TestConnect:
    def test_the_key_buys_a_token(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sent: list[Request] = []

        def send(request: Request) -> Response:
            sent.append(request)
            return Response(200, '{"access_token": "test-token"}')

        keychain = fake_keychain('    "acct"<blob>="test-id"\n')
        monkeypatch.setattr(tailnet, "_read_keychain", keychain)
        connected = tailnet.connect("test", send)
        assert connected.token.get_secret_value() == "test-token"
        assert sent[0].body == "client_id=test-id&client_secret=test-secret"
        assert "test-secret" not in repr(sent[0])
        assert "test-token" not in repr(connected)

    def test_a_key_without_a_client_id_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tailnet, "_read_keychain", fake_keychain(""))
        with pytest.raises(KeychainError, match="no client ID"):
            tailnet.connect("test", lambda _request: Response(200, "{}"))

    def test_an_unreadable_answer_never_shows_the_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        keychain = fake_keychain('"acct"<blob>="test-id"')
        monkeypatch.setattr(tailnet, "_read_keychain", keychain)
        answer = Response(200, '{"token": "tskey-leaked"}')
        with pytest.raises(ApiError) as caught:
            tailnet.connect("test", lambda _request: answer)
        assert "tskey-leaked" not in str(caught.value)
        assert caught.value.__suppress_context__
