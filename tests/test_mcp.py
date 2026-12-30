"""Offline tests of how an agent finds and uses the tools."""

import io
import json
from pathlib import Path

import pytest
from gatekeeper.door import PLACE
from gatekeeper.mcp import serve
from gatekeeper.messages import Wish
from lib.json_shapes import as_object, as_objects


def talk(*messages: dict[str, object]) -> list[dict[str, object]]:
    answers = io.StringIO()
    serve(io.StringIO("".join(json.dumps(one) + "\n" for one in messages)), answers)
    return [as_object(json.loads(line)) for line in answers.getvalue().splitlines()]


def ask(method: str, parameters: object = None) -> dict[str, object]:
    (answer,) = talk({"id": 7, "method": method, "params": parameters})
    assert answer["id"] == 7
    return answer


def test_it_introduces_itself_and_leaves_notes_unanswered() -> None:
    first, second = talk(
        {"id": 1, "method": "initialize", "params": {}},
        {"method": "notifications/initialized"},
        {"id": "two", "method": "ping"},
    )
    assert "tools" in as_object(as_object(first["result"])["capabilities"])
    assert second == {"jsonrpc": "2.0", "id": "two", "result": {}}


def test_it_offers_every_tool() -> None:
    tools = as_objects(as_object(ask("tools/list")["result"])["tools"])
    assert {tool["name"] for tool in tools} == set(Wish)


@pytest.mark.parametrize(
    ("method", "parameters", "code"),
    [
        ("tools/other", None, -32601),
        ("tools/call", None, -32602),
        ("tools/call", {"name": Wish.CONFIRM_PUSH}, -32602),
        ("tools/call", {"name": "other", "arguments": {}}, -32602),
        ("tools/call", {"name": "git-receive-pack", "arguments": {}}, -32602),
    ],
)
def test_it_refuses_what_it_does_not_know(
    method: str, parameters: object, code: int
) -> None:
    assert as_object(ask(method, parameters)["error"])["code"] == code


def test_it_says_so_if_the_gatekeeper_is_not_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(PLACE, str(tmp_path / "none"))
    answer = ask("tools/call", {"name": Wish.CONFIRM_PUSH, "arguments": {}})
    result = as_object(answer["result"])
    assert result["isError"] is True
    assert "can't be reached" in str(result["content"])
