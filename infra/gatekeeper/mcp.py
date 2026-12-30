"""Offers the tools to an agent. It runs in the project's account and only passes them on.

It speaks MCP, the protocol for tools of coding agents: one message in JSON per line. The
tool that confirms a push is marked so that the agent's program asks you on every call. That
protects you from mistakes. A hostile program in the project could go around it, and would
still be held by all the other rules of the gatekeeper.
"""

import json
import sys
from collections.abc import Mapping
from typing import IO, Final

from lib.json_shapes import as_object

from gatekeeper.door import ask
from gatekeeper.messages import GateError, Wish
from gatekeeper.tools import TOOLS

PROTOCOL: Final = "2025-06-18"
NO_SUCH_METHOD: Final = -32601
WRONG_PARAMETERS: Final = -32602


def serve(messages: IO[str], answers: IO[str]) -> None:
    for line in messages:
        message = as_object(json.loads(line))
        if "id" in message:  # all others are notes that nobody waits for
            reply = {"jsonrpc": "2.0", "id": message["id"], **_reply_to(message)}
            answers.write(json.dumps(reply) + "\n")
            answers.flush()


def _reply_to(message: Mapping[str, object]) -> dict[str, object]:
    match message.get("method"):
        case "initialize":
            return {
                "result": {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "sleipnr", "version": "1"},
                }
            }
        case "ping":
            return {"result": {}}
        case "tools/list":
            return {"result": {"tools": TOOLS}}
        case "tools/call":
            return _call(message.get("params"))
        case _:
            return _error(NO_SUCH_METHOD, "There is no such method.")


def _call(parameters: object) -> dict[str, object]:
    """Of the tool that confirms a push, Claude Code sends this only after your yes."""
    try:
        called = as_object(parameters)
        wish = Wish(str(called.get("name")))
        details = as_object(called.get("arguments"))
    except ValueError as problem:
        return _error(WRONG_PARAMETERS, str(problem))
    try:
        text, failed = json.dumps(ask(wish, details), ensure_ascii=False), False
    except (GateError, ValueError) as problem:
        text, failed = str(problem), True
    content = [{"type": "text", "text": text}]
    return {"result": {"content": content, "isError": failed}}


def _error(code: int, message: str) -> dict[str, object]:
    return {"error": {"code": code, "message": message}}


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
