"""Offline tests of the question whether everyone can read a repository."""

from collections.abc import Generator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
from gatekeeper.settings import Settings
from gatekeeper.visibility import is_public


@dataclass(frozen=True, slots=True)
class Api:
    address: str
    keys_seen: list[str | None]


@pytest.fixture
def api() -> Generator[Api]:
    """Sends everyone who asks for the old name on to the new one."""
    keys_seen: list[str | None] = []

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            keys_seen.append(self.headers.get("Authorization"))
            is_old = self.path == "/repos/me/old"
            self.send_response(301 if is_old else 200)
            if is_old:
                self.send_header("Location", "/repos/me/new")
            self.end_headers()
            self.wfile.write(b'{"private": true}')

        def log_message(self, *_: object) -> None:
            """Quiet."""

    with HTTPServer(("127.0.0.1", 0), Answer) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield Api(f"http://127.0.0.1:{server.server_port}", keys_seen)
        server.shutdown()


def settings(root: Path, api: str) -> Settings:
    (root / "keys").mkdir()
    (root / "keys/me@old").write_text("made-up\n")
    return Settings(
        github="",
        api=api,
        state=root,
        keys=root / "keys",
        work=root,
        shared_list=root / "none",
        repositories={},
    )


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ('{"private": true}', False),
        ('{"private": false}', True),
        ('{"private": "true"}', True),
        ("{}", True),
        ("[]", True),
        ("not JSON", True),
    ],
)
def test_only_a_clear_answer_makes_it_private(
    tmp_path: Path, facts: str, expected: bool
) -> None:
    (tmp_path / "repos/me").mkdir(parents=True)
    (tmp_path / "repos/me/old").write_text(facts)
    assert is_public(settings(tmp_path, tmp_path.as_uri()), "me/old") is expected


def test_no_answer_counts_as_public(tmp_path: Path) -> None:
    assert is_public(settings(tmp_path, tmp_path.as_uri()), "me/old")


def test_the_key_stays_at_the_address_it_is_for(tmp_path: Path, api: Api) -> None:
    assert not is_public(settings(tmp_path, api.address), "me/old")
    assert api.keys_seen == ["Bearer made-up", None]
