"""Offline tests of the commands that deploy and call the wake function."""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
import wake
from fakes import DEV1, EXAMPLE, INFRA
from lib import watcher
from lib.aws import AwsError
from lib.common import ConfigError
from wake import Access

SECRET = "the-right-secret"


@dataclass(slots=True)
class FakeStacks:
    """The server exists. The wake function exists once it was deployed."""

    fails: bool = False
    deployed: list[str] = field(default_factory=list)

    def __call__(self, arguments: Sequence[str]) -> str:
        if arguments[1] == "deploy":
            if self.fails:
                raise AwsError("not allowed")
            self.deployed = list(arguments)
        if arguments[1] != "describe-stacks":
            return ""
        if arguments[-1] == "wake-dev1" and not self.deployed:
            raise AwsError("Stack with id wake-dev1 does not exist")
        outputs = {"InstanceId": "i-1", "Address": "https://example.on.aws/"}
        rows = [{"OutputKey": k, "OutputValue": v} for k, v in outputs.items()]
        return json.dumps(
            {"Stacks": [{"StackStatus": "CREATE_COMPLETE", "Outputs": rows}]}
        )


class TestApply:
    @pytest.fixture
    def saved(self, monkeypatch: pytest.MonkeyPatch) -> list[Access]:
        saved: list[Access] = []
        monkeypatch.setattr(wake, "save_access", lambda _, access: saved.append(access))
        return saved

    def test_the_secret_is_saved_and_only_its_hash_is_sent(
        self, saved: list[Access]
    ) -> None:
        aws = FakeStacks()
        wake.apply(aws, DEV1, Access(secret=SECRET))
        sent = " ".join(aws.deployed)
        assert SECRET not in sent
        assert hashlib.sha256(SECRET.encode()).hexdigest() in sent
        assert saved[-1] == Access(secret=SECRET, address="https://example.on.aws/")

    def test_a_failed_deploy_does_not_lose_the_secret(
        self, saved: list[Access]
    ) -> None:
        with pytest.raises(AwsError):
            wake.apply(FakeStacks(fails=True), DEV1, Access(secret=SECRET))
        assert [access.secret for access in saved] == [SECRET]

    def test_every_secret_is_long_and_new(self) -> None:
        first, second = wake.new_access().secret, wake.new_access().secret
        assert first != second
        assert len(first) >= 43  # 256 random bits

    def test_a_config_without_a_profile_is_an_error(self) -> None:
        with pytest.raises(ConfigError, match="no wake_profile"):
            wake.signed_in(DEV1.model_copy(update={"wake_profile": None}))


class FakeFunction(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["content-length"]))
        allowed = json.loads(body) == {"secret": SECRET}
        self.send_response(200 if allowed else 403)
        self.end_headers()
        self.wfile.write(b"dev1 is waking up." if allowed else b"Refused.")

    def log_message(self, *_: object) -> None:
        """Keep the test output clean."""


class TestWaking:
    @pytest.fixture
    def address(self) -> Iterator[str]:
        """A function that runs on this Mac only."""
        with HTTPServer(("127.0.0.1", 0), FakeFunction) as function:
            thread = Thread(target=function.serve_forever, args=(0.01,))
            thread.start()
            yield f"http://127.0.0.1:{function.server_port}/"
            function.shutdown()
            thread.join()

    def test_the_answer_is_passed_on(self, address: str) -> None:
        answer = wake.wake_up(Access(secret=SECRET, address=address))
        assert answer == "dev1 is waking up."

    def test_a_refusal_is_an_error(self, address: str) -> None:
        with pytest.raises(wake.WakeError, match="Refused"):
            wake.wake_up(Access(secret="old", address=address))

    def test_an_address_that_does_not_answer_is_an_error(self) -> None:
        with pytest.raises(wake.WakeError, match="Cannot reach"):
            wake.wake_up(Access(secret=SECRET, address="http://127.0.0.1:1/"))

    @pytest.mark.parametrize("command", ["now", "phone", "watch"])
    def test_a_server_that_was_never_applied_is_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
    ) -> None:
        monkeypatch.setattr(wake, "find_access", lambda _: None)
        monkeypatch.setattr(watcher, "AGENTS", tmp_path)
        with pytest.raises(wake.WakeError, match="Run apply first"):
            wake.run([command, str(EXAMPLE)])
        assert list(tmp_path.iterdir()) == []


class TestTemplate:
    def test_the_values_have_the_names_the_template_uses(self) -> None:
        text = (INFRA / "aws/wake.yaml").read_text()
        for name in wake.template(FakeStacks(), DEV1, SECRET).values:
            assert f"\n  {name}:\n" in text
