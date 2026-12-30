"""The tool with which an agent asks you for a yes to a push.

It speaks MCP, the protocol for tools of coding agents: one message in JSON per line. The
tool is marked so that the agent's program asks you on every call. That protects you from
mistakes. A hostile program in the project could go around it, and would still be held by
all the other rules of the gatekeeper.
"""

import json
import sys
from collections.abc import Mapping
from typing import IO, Final

from lib.json_shapes import as_object

from gatekeeper.answers import LASTS_SECONDS
from gatekeeper.door import pass_on_yes
from gatekeeper.messages import CONFIRM_TOOL

PROTOCOL: Final = "2025-06-18"
NO_SUCH_METHOD: Final = -32601
WRONG_PARAMETERS: Final = -32602
AGREED: Final = f"The person said yes. Push again within {LASTS_SECONDS // 60} minutes."
TOOL: Final[Mapping[str, object]] = {
    "name": CONFIRM_TOOL,
    "title": "Push to a public repository",
    "description": (
        "Asks the person you work for whether a push may go to a public repository. Call "
        "it only after git push told you to, with exactly the values that it printed. "
        "After a yes, push again."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "repository": {"type": "string"},
            "branch": {"type": "string"},
            "commit": {"type": "string"},
            "private_files": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["repository", "branch", "commit", "private_files"],
    },
    "_meta": {"anthropic/requiresUserInteraction": True},
}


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
            return {"result": {"tools": [TOOL]}}
        case "tools/call":
            return _call(message.get("params"))
        case _:
            return _error(NO_SUCH_METHOD, "There is no such method.")


def _call(parameters: object) -> dict[str, object]:
    """Claude Code only sends this after you said yes."""
    try:
        name = as_object(parameters).get("name")
        question = as_object(as_object(parameters).get("arguments"))
    except ValueError as error:
        return _error(WRONG_PARAMETERS, str(error))
    if name != CONFIRM_TOOL:
        return _error(WRONG_PARAMETERS, "There is no such tool.")
    problem = pass_on_yes(question)
    content = [{"type": "text", "text": problem or AGREED}]
    return {"result": {"content": content, "isError": problem is not None}}


def _error(code: int, message: str) -> dict[str, object]:
    return {"error": {"code": code, "message": message}}


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
