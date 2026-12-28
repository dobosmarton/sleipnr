"""Tailscale's sign-in pages, which open in your browser."""

import subprocess

from lib.progress import your_turn
from lib.terminal import is_only_for_you


def open_link(link: str) -> None:
    subprocess.run(["open", link], check=True)


def way_back(link: str) -> str:
    """How to get a closed page back. Whoever has the link could use it."""
    if is_only_for_you():
        return f"Closed the page? Open it again, and don't share this link:\n  {link}"
    return "Closed the page? Press Ctrl-C and run the same command again."


def open_sign_in_page(link: str, what_to_do: str) -> None:
    open_link(link)
    your_turn(f"{what_to_do}\n\n{way_back(link)}")
