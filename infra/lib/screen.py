"""Everything the wizard shows and asks."""

import re
import subprocess
from collections.abc import Sequence
from typing import Protocol

from rich.prompt import Confirm, Prompt
from rich.text import Text

from lib.common import InfraError
from lib.progress import CONSOLE, your_turn


class StoppedError(InfraError):
    pass


class Screen(Protocol):
    def heading(self, text: str) -> None: ...
    def say(self, text: str) -> None: ...
    def your_turn(self, text: str) -> None: ...
    def done(self, text: str) -> None: ...
    def missing(self, text: str) -> None: ...
    def unknown(self, text: str) -> None: ...
    def confirm(self, question: str) -> bool: ...
    def ask(self, question: str, pattern: str, default: str = "") -> str: ...
    def ask_secret(self, question: str) -> str: ...
    def choose(self, question: str, options: Sequence[str], default: str) -> str: ...
    def wait_for_enter(self, text: str) -> None: ...
    def open_page(self, address: str) -> None: ...


def insist(screen: Screen, question: str) -> None:
    """Go on only after a yes."""
    if not screen.confirm(question):
        raise StoppedError(
            "Stopped, as you asked. Run the same command to continue here."
        )


def insist_on_name(screen: Screen, purpose: str, name: str) -> None:
    """For what can't be undone. A yes is typed too easily."""
    if screen.ask(f"To {purpose}, type {name}", ".*") != name:
        raise StoppedError("That is not the name, so nothing was deleted or replaced.")


def _question(text: str) -> Text:
    """In the color of the frame around your turn, because an answer is one too."""
    return Text(text, style="bold yellow")


class Terminal:
    """Texts are never read as markup: they can hold an error from AWS or a file name."""

    def __init__(self) -> None:
        self._console = CONSOLE

    def _print(self, sign: str, style: str, text: str) -> None:
        self._console.print(Text(sign, style=style), Text(text), sep="  ")

    def heading(self, text: str) -> None:
        self._console.print()
        self._console.print(Text(text, style="bold"))

    def say(self, text: str) -> None:
        self._console.print(Text(text))

    def your_turn(self, text: str) -> None:
        your_turn(text)

    def done(self, text: str) -> None:
        self._print("✓", "green", text)

    def missing(self, text: str) -> None:
        self._print("○", "yellow", text)

    def unknown(self, text: str) -> None:
        self._print("?", "red", text)

    def confirm(self, question: str) -> bool:
        return Confirm.ask(_question(question), console=self._console, default=False)

    def ask(self, question: str, pattern: str, default: str = "") -> str:
        while True:
            answer = Prompt.ask(
                _question(question), console=self._console, default=default or None
            )
            if answer and re.fullmatch(pattern, answer.strip()):
                return answer.strip()
            self.say("That doesn't look right. Please try again.")

    def ask_secret(self, question: str) -> str:
        asked = Prompt.ask(_question(question), console=self._console, password=True)
        return asked.strip()

    def choose(self, question: str, options: Sequence[str], default: str) -> str:
        return Prompt.ask(
            _question(question),
            console=self._console,
            choices=list(options),
            default=default,
        )

    def wait_for_enter(self, text: str) -> None:
        self.your_turn(text)
        self._console.input(_question("Press Enter when that is done. "))

    def open_page(self, address: str) -> None:
        self.say(f"Opening {address}")
        subprocess.run(["open", address], check=True)
