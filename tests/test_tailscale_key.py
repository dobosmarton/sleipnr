"""Offline tests of making the limited key. No test reaches Tailscale or the Keychain."""

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fakes import DEV1, FakeScreen, config_with
from lib import tailscale_key
from lib.common import InfraError
from lib.config_files import ConfigFiles
from lib.keychain import KeychainError
from lib.screen import StoppedError
from lib.tailscale_api import RIGHTS, ApiError, Request, Response
from lib.tailscale_key import LentAccess
from pydantic import SecretStr
from steps import network
from steps.context import Context

LENT = "tskey-api-kLENT-madeup"
CREATED = {"id": "kNEW", "key": "tskey-client-kNEW-madeup"}


@dataclass(slots=True)
class FakeTailscale:
    policy: dict[str, object] = field(default_factory=dict)
    refuses: dict[str, int] = field(default_factory=dict)
    log: list[str] = field(default_factory=list)
    asked_for: dict[str, object] = field(default_factory=dict)
    keys: list[dict[str, str]] = field(default_factory=list)

    def send(self, request: Request) -> Response:
        assert request.headers["Authorization"] == f"Bearer {LENT}"
        call = f"{request.method} {request.path.removeprefix('/api/v2/tailnet/-/')}"
        self.log.append(call)
        if status := self.refuses.get(call):
            return Response(status, "{}")
        body = json.loads(request.body) if request.body else {}
        match call:
            case "GET acl":
                return Response(200, json.dumps(self.policy), '"v1"')
            case "GET settings":
                return Response(200, '{"devicesApprovalOn": true}')
            case "GET keys":
                return Response(200, json.dumps({"keys": self.keys}))
            case "POST acl":
                assert request.headers["If-Match"] == '"v1"'
                self.policy = body
            case "POST keys":
                self.asked_for = body
                return Response(200, json.dumps(CREATED))
        return Response(200, "{}")


@pytest.fixture
def context(tmp_path: Path) -> Context:
    files = ConfigFiles("dev1", tmp_path)
    files.save_server(DEV1)
    files.save_tailnet(config_with(1))
    return Context(FakeScreen(answers=[LENT]), files)


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    saved: list[tuple[str, str, str]] = []
    monkeypatch.setattr(network, "save_guarded_item", lambda *item: saved.append(item))
    return saved


def use(monkeypatch: pytest.MonkeyPatch, fake: FakeTailscale) -> None:
    monkeypatch.setattr(
        network, "LentAccess", lambda token: LentAccess(token, fake.send)
    )


def with_tag() -> FakeTailscale:
    return FakeTailscale(policy={"tagOwners": {"tag:server": ["you@example.com"]}})


def shown_by(context: Context) -> str:
    assert isinstance(context.screen, FakeScreen)
    return "\n".join([*context.screen.shown, *context.screen.questions])


def test_it_makes_a_limited_key_and_gives_the_access_token_back(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = with_tag()
    use(monkeypatch, fake)
    network.make_key(context)
    assert saved == [("test", CREATED["id"], CREATED["key"])]
    assert fake.log[-3:] == ["POST keys", "GET keys", "DELETE keys/kLENT"]
    assert "POST acl" not in fake.log
    assert fake.asked_for["keyType"] == "client"
    assert fake.asked_for["tags"] == ["tag:server"]
    assert fake.asked_for["scopes"] == [*RIGHTS, "devices:posture_attributes"]


def test_no_secret_is_ever_shown(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, with_tag())
    network.make_key(context)
    assert saved
    assert LENT not in shown_by(context)
    assert CREATED["key"] not in shown_by(context)


def test_a_missing_tag_is_added_after_a_yes_and_the_rules_stay(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeTailscale(policy={"grants": ["mine"], "tagOwners": {"tag:other": []}})
    use(monkeypatch, fake)
    network.make_key(context)
    owners = {"tag:other": [], "tag:server": ["you@example.com"]}
    assert fake.policy == {"grants": ["mine"], "tagOwners": owners}
    assert saved


def test_without_that_yes_nothing_changes_and_the_token_is_still_deleted(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeTailscale()
    use(monkeypatch, fake)
    assert isinstance(context.screen, FakeScreen)
    context.screen.says_yes = False
    with pytest.raises(StoppedError):
        network.make_key(context)
    assert fake.log == ["GET acl", "GET settings", "DELETE keys/kLENT"]
    assert saved == []


def test_somebody_without_the_role_is_told_who_can_do_it(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = with_tag()
    fake.refuses["POST keys"] = 403
    use(monkeypatch, fake)
    with pytest.raises(InfraError, match="owner or admin"):
        network.make_key(context)
    assert fake.log[-1] == "DELETE keys/kLENT"


def test_you_are_told_if_the_access_token_is_still_there(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = with_tag()
    fake.refuses["DELETE keys/kLENT"] = 500
    use(monkeypatch, fake)
    network.make_key(context)
    assert "missing: Delete the access token yourself" in shown_by(context)
    assert saved


def listed(key_id: str, kind: str, description: str) -> dict[str, str]:
    return {"id": key_id, "keyType": kind, "description": description}


def test_only_the_wizards_older_keys_for_this_server_are_deleted(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = with_tag()
    fake.keys = [
        listed("kNEW", "client", "Sleipnr wizard for dev1"),
        listed("kOLD", "client", "Sleipnr wizard for dev1"),
        listed("kDEV2", "client", "Sleipnr wizard for dev2"),
        listed("kAUTH", "auth", "Sleipnr wizard for dev1"),
        {"id": "kLENT", "keyType": "api"},
    ]
    use(monkeypatch, fake)
    network.make_key(context)
    deleted = [call for call in fake.log if call.startswith("DELETE")]
    assert deleted == ["DELETE keys/kOLD", "DELETE keys/kLENT"]
    assert saved


@pytest.mark.parametrize("status", [403, 500])
def test_an_older_key_that_stays_does_not_stop_the_setup(
    context: Context,
    saved: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    fake = with_tag()
    fake.refuses["GET keys"] = status
    use(monkeypatch, fake)
    network.make_key(context)
    assert "missing: Delete older keys" in shown_by(context)
    assert fake.log[-1] == "DELETE keys/kLENT"
    assert saved


def test_a_key_that_could_not_be_saved_is_deleted_again(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_item: str) -> None:
        raise KeychainError("not saved")

    fake = with_tag()
    use(monkeypatch, fake)
    monkeypatch.setattr(network, "save_guarded_item", fail)
    with pytest.raises(KeychainError):
        network.make_key(context)
    deleted = [call for call in fake.log if call.startswith("DELETE")]
    assert deleted == ["DELETE keys/kNEW", "DELETE keys/kLENT"]


@pytest.mark.parametrize(
    "pasted", ["", "tskey-client-kA-b", "tskey-api-kA", f"{LENT}/../../device"]
)
def test_anything_else_is_refused_before_it_is_sent(pasted: str) -> None:
    with pytest.raises(ApiError, match="not an access token") as caught:
        tailscale_key.LentAccess(SecretStr(pasted))
    assert not pasted or pasted not in str(caught.value)
