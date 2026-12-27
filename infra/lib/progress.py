"""What you see while something takes a while, and when it is your turn."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.text import Text

# Shared with screen.py, so that other lines appear above the moving one.
CONSOLE: Final = Console(highlight=False)
PANEL_WIDTH: Final = 88


def your_turn(text: str) -> None:
    """A frame around what only you can do. Everything outside a frame is just news."""
    if not CONSOLE.is_terminal:
        print(f"Your turn: {text}", flush=True)
        return
    width = min(PANEL_WIDTH, CONSOLE.width)
    frame = Panel(
        Text(text),
        title="Your turn",
        title_align="left",
        border_style="bold yellow",
        width=width,
    )
    CONSOLE.print(frame)


@contextmanager
def working(what: str) -> Generator[None]:
    """The line is gone afterwards. Without a terminal, it is an ordinary line."""
    if not CONSOLE.is_terminal:
        print(f"{what} ...", flush=True)
        yield
        return
    text = TextColumn("{task.description}", markup=False)
    columns = (SpinnerColumn(), text, TimeElapsedColumn())
    with Progress(*columns, console=CONSOLE, transient=True) as progress:
        progress.add_task(what, total=None)
        yield
