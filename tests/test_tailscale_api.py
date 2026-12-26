"""Offline tests. No test reaches Tailscale or the Keychain."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from fakes import config_with
from lib import tailscale_api
from lib.keychain import KeychainError
from lib.tailnet_rules import build_policy
from lib.tailscale_api import (
    ApiError,
    KeyRefusedError,
    ListedDevice,
    NotAllowedError,
    Request,
    Response,
    TailnetApi,
    apply_plan,
    make_plan,
)
from pydantic import SecretStr

OPEN_TO_ALL = {"grants": [{"src": ["*"], "dst": ["*"], "ip": ["*"]}]}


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

    def tailnet(self) -> TailnetApi:
        return TailnetApi(self.send, SecretStr("test-token"))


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
            return Response(200, '{"access_token": "test-token", "scope": "dns a"}')

        keychain = fake_keychain('    "acct"<blob>="test-id"\n')
        monkeypatch.setattr(tailscale_api, "_read_keychain", keychain)
        connected = tailscale_api.connect("test", send)
        assert connected.token.get_secret_value() == "test-token"
        assert connected.rights == {"dns", "a"}
        assert sent[0].body == "client_id=test-id&client_secret=test-secret"
        assert "test-secret" not in repr(sent[0])
        assert "test-token" not in repr(connected)

    def test_a_key_without_a_client_id_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tailscale_api, "_read_keychain", fake_keychain(""))
        with pytest.raises(KeychainError, match="no client ID"):
            tailscale_api.connect("test", lambda _request: Response(200, "{}"))

    def test_a_deleted_key_is_told_apart_from_other_errors(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        keychain = fake_keychain('"acct"<blob>="test-id"')
        monkeypatch.setattr(tailscale_api, "_read_keychain", keychain)
        answer = Response(401, '{"message": "API token invalid"}')
        with pytest.raises(KeyRefusedError, match="no longer accepts"):
            tailscale_api.connect("test", lambda _request: answer)

    def test_an_unreadable_answer_never_shows_the_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        keychain = fake_keychain('"acct"<blob>="test-id"')
        monkeypatch.setattr(tailscale_api, "_read_keychain", keychain)
        answer = Response(200, '{"token": "tskey-leaked"}')
        with pytest.raises(ApiError) as caught:
            tailscale_api.connect("test", lambda _request: answer)
        assert "tskey-leaked" not in str(caught.value)
        assert caught.value.__suppress_context__


class TestNames:
    @staticmethod
    def api(magic_dns: bool, https: bool | None, sent: list[Request]) -> TailnetApi:
        def send(request: Request) -> Response:
            sent.append(request)
            dns = {"magicDNS": magic_dns}
            settings = {"devicesApprovalOn": True, "httpsEnabled": https}
            return Response(200, json.dumps({**dns, **settings}))

        return TailnetApi(send, SecretStr("test-token"), frozenset({"dns"}))

    @pytest.mark.parametrize(
        ("magic_dns", "https", "on"),
        [(True, True, True), (False, True, False), (True, None, False)],
    )
    def test_both_must_be_on(
        self, magic_dns: bool, https: bool | None, on: bool
    ) -> None:
        assert self.api(magic_dns, https, []).names_are_on() is on

    def test_turning_them_on_changes_nothing_else(self) -> None:
        sent: list[Request] = []
        self.api(False, False, sent).turn_on_names()
        assert [request.body for request in sent] == [
            '{"magicDNS": true}',
            '{"httpsEnabled": true}',
        ]


def test_a_missing_right_is_told_apart_from_other_errors() -> None:
    api = TailnetApi(lambda _request: Response(403, "{}"), SecretStr("test-token"))
    with pytest.raises(NotAllowedError, match="lacks a right"):
        api.devices()


def test_removing_without_the_right_does_not_even_ask_tailscale() -> None:
    def send(_request: Request) -> Response:
        raise AssertionError("asked")

    api = TailnetApi(send, SecretStr(""), frozenset({"devices:core:read"}))
    device = ListedDevice(nodeId="1", name="dev1", user="you", authorized=True)
    with pytest.raises(NotAllowedError, match="devices:core"):
        api.remove(device)
    assert "devices:core" in api.missing_rights()
