"""How this Mac and a file account talk: a line of JSON, and then the bytes of a file.

The server's half is internal/exchange/protocol.go. If you change one, change the other.
"""

import json
from collections.abc import Mapping
from typing import IO, Final

# Enough for the names and fingerprints of all files that a project may share.
MAX_LINE_BYTES: Final = 4 * 1024**2
# In nanoseconds, in the year 2116. No file system has a problem with it.
LATEST_TIME: Final = 2**62


class FrameError(Exception):
    pass


def send(
    stream: IO[bytes], message: Mapping[str, object], contents: bytes = b""
) -> None:
    stream.write(json.dumps(message).encode() + b"\n" + contents)
    stream.flush()


def receive_line(stream: IO[bytes]) -> bytes | None:
    """The next message, not yet read as JSON. None if the other side has left."""
    line = stream.readline(MAX_LINE_BYTES)
    if not line:
        return None
    if not line.endswith(b"\n"):
        raise FrameError("A message is too long, or broke off.")
    return line


def receive_contents(stream: IO[bytes], size: int) -> bytes:
    contents = stream.read(size)
    if len(contents) != size:
        raise FrameError("A file broke off.")
    return contents
