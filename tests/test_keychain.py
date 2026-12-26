"""Offline tests. No test reaches the real Keychain."""

import subprocess
from dataclasses import dataclass, field

import pytest
from lib import keychain

SECRET = '{"secret":"a b"}'


@dataclass(slots=True)
class FakeSecurity:
    """Answers like the security command, and remembers how it was called."""

    answer: str = f"{SECRET}\n"
    code: int = 0
    arguments: list[str] = field(default_factory=list)
    typed: list[str] = field(default_factory=list)

    def run(
        self, command: list[str], **options: object
    ) -> subprocess.CompletedProcess[str]:
        self.arguments += command
        self.typed.append(str(options.get("input", "")))
        return subprocess.CompletedProcess(command, self.code, self.answer, "")


@pytest.fixture
def security(monkeypatch: pytest.MonkeyPatch) -> FakeSecurity:
    fake = FakeSecurity()
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


def test_a_missing_item_is_none(security: FakeSecurity) -> None:
    security.code = 44
    assert keychain.read_item("test") is None


def test_other_programs_cannot_see_the_secret(security: FakeSecurity) -> None:
    keychain.save_item("test", "dev1", SECRET)
    seen = " ".join(security.arguments)
    assert SECRET not in seen
    assert SECRET.encode().hex() not in seen
    assert SECRET.encode().hex() in security.typed[0]


def test_a_secret_that_was_not_saved_is_reported(security: FakeSecurity) -> None:
    security.answer = "an older one\n"
    with pytest.raises(keychain.KeychainError, match="did not save") as caught:
        keychain.save_item("test", "dev1", SECRET)
    assert SECRET not in str(caught.value)


def test_macos_guards_the_tailscale_key(security: FakeSecurity) -> None:
    keychain.save_guarded_item("test", "id", SECRET)
    (added,) = [typed for typed in security.typed if typed.startswith("add-")]
    assert ' -T "" ' in added
    assert SECRET not in " ".join(security.arguments)
