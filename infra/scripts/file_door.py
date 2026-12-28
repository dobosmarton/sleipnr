#!/usr/bin/python3 -I
"""The login program of a project's file account, such as p1-files.

It takes the place of a shell, and ignores every command. All it does is connect the Mac
to the project's exchange (exchange.py), which runs as a service of the project itself.
The account has no other rights, not even to the project's files.
"""

import os
import pwd
import socket
import sys
from threading import Thread
from typing import Final

CHUNK_BYTES: Final = 64 * 1024


def pass_on_requests(exchange: socket.socket) -> None:
    while chunk := os.read(sys.stdin.fileno(), CHUNK_BYTES):
        exchange.sendall(chunk)
    exchange.shutdown(socket.SHUT_WR)


def pass_on_answers(exchange: socket.socket) -> None:
    while chunk := exchange.recv(CHUNK_BYTES):
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()


def main() -> int:
    if sys.stdin.isatty():
        print("This account only exchanges shared files. It opens no terminal.")
        return 1
    project = pwd.getpwuid(os.getuid()).pw_name.removesuffix("-files")
    with socket.socket(socket.AF_UNIX) as exchange:
        exchange.connect(f"/run/sleipnr-files/{project}/exchange")
        Thread(target=pass_on_requests, args=(exchange,), daemon=True).start()
        pass_on_answers(exchange)
    return 0


if __name__ == "__main__":
    status = main()
    # The thread may still wait for a request that nobody will answer.
    os._exit(status)
