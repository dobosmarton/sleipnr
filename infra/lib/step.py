"""One step of the wizard, and going through all of them.

A step keeps no notes. Its check looks at the real thing each time, so the wizard can stop
at any point and continue later.
"""

from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Final

from lib.common import InfraError
from lib.progress import working
from lib.screen import Screen

# Behind the sign that a line starts with.
INDENT: Final = " " * 5


class NotYetError(InfraError):
    """A check looked, and found something that is still to be done."""


class WaitingError(InfraError):
    """A check needs what an earlier step sets up. Nothing can be done here yet."""


class StepError(InfraError):
    pass


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    why: str
    # Returns what it found. Any error that is not a NotYetError means: it could not look.
    check: Callable[[], str]
    do: Callable[[], None]
    # Not part of the setup itself, such as waking the server for the steps after it.
    only_in_setup: bool = False


def below_each_other(results: Iterable[str]) -> str:
    """For a step that looks at several things."""
    return f"\n{INDENT}".join(results)


def set_up(steps: Sequence[Step], screen: Screen) -> None:
    """Do what is missing. If a check could not look, this stops and changes nothing."""
    for number, step in enumerate(steps, start=1):
        screen.heading(f"{number}/{len(steps)}  {step.title}")
        try:
            with working("Looking"):
                found = step.check()
        except NotYetError as missing:
            screen.say(step.why)
            screen.say(str(missing))
            step.do()
            found = _check_again(step)
        screen.done(found)


def _check_again(step: Step) -> str:
    try:
        with working("Looking at the result"):
            return step.check()
    except NotYetError as missing:
        raise StepError(f"{step.title} is still not done. {missing}") from missing


def show_status(steps: Sequence[Step], screen: Screen) -> bool:
    """Only look. True if everything is done."""
    all_done = True
    shown = [step for step in steps if not step.only_in_setup]
    # Most of the time is waiting for answers, so all checks wait at the same time.
    with working("Looking"), ThreadPoolExecutor(max_workers=len(steps)) as pool:
        looks = [pool.submit(step.check) for step in shown]
        for step, look in zip(shown, looks, strict=True):
            try:
                screen.done(f"{step.title}: {look.result()}")
            except (NotYetError, WaitingError) as missing:
                all_done = False
                screen.missing(f"{step.title}: {missing}")
            except InfraError as problem:
                all_done = False
                screen.unknown(f"{step.title}: {problem}")
    return all_done
