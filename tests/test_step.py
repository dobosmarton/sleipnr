"""Offline tests of going through the steps."""

from dataclasses import dataclass, field

import pytest
from fakes import FakeScreen
from lib.common import InfraError
from lib.step import (
    NotYetError,
    Step,
    StepError,
    WaitingError,
    set_up,
    show_status,
)


@dataclass(slots=True)
class Work:
    """A step whose result is really there or not, like a server in AWS."""

    is_there: bool = False
    works: bool = True
    problem: str = ""
    times_done: int = 0
    only_in_setup: bool = False
    log: list[str] = field(default_factory=list)

    def check(self) -> str:
        if self.problem:
            raise InfraError(self.problem)
        if not self.is_there:
            raise NotYetError("nothing there")
        return "it is there"

    def do(self) -> None:
        self.times_done += 1
        self.is_there = self.works

    def step(self) -> Step:
        return Step("Work", "Because.", self.check, self.do, self.only_in_setup)


def test_what_is_done_is_skipped() -> None:
    work = Work(is_there=True)
    set_up([work.step()], FakeScreen())
    assert work.times_done == 0


def test_what_is_missing_is_done_and_checked() -> None:
    work, screen = Work(), FakeScreen()
    set_up([work.step()], screen)
    assert work.times_done == 1
    assert screen.shown[-1] == "done: it is there"


def test_a_step_that_had_no_effect_stops_the_rest() -> None:
    broken, later = Work(works=False), Work()
    with pytest.raises(StepError, match="still not done"):
        set_up([broken.step(), later.step()], FakeScreen())
    assert later.times_done == 0


def test_a_check_that_could_not_look_changes_nothing() -> None:
    work = Work(problem="no network")
    with pytest.raises(InfraError, match="no network"):
        set_up([work.step()], FakeScreen())
    assert work.times_done == 0


def test_a_second_run_continues_where_the_first_one_stopped() -> None:
    first, second = Work(), Work(works=False)
    steps = [first.step(), second.step()]
    with pytest.raises(StepError):
        set_up(steps, FakeScreen())
    second.works = True
    set_up(steps, FakeScreen())
    assert (first.times_done, second.times_done) == (1, 2)


def test_what_waits_for_an_earlier_step_is_shown_but_never_done() -> None:
    def wait() -> str:
        raise WaitingError("later")

    work, screen = Work(), FakeScreen()
    step = Step("Work", "Because.", wait, work.do)
    assert not show_status([step], screen)
    assert screen.shown == ["missing: Work: later"]
    with pytest.raises(WaitingError):
        set_up([step], screen)
    assert work.times_done == 0


def test_status_only_looks() -> None:
    works = [Work(is_there=True), Work(), Work(problem="asleep")]
    screen = FakeScreen()
    assert not show_status([work.step() for work in works], screen)
    assert [work.times_done for work in works] == [0, 0, 0]
    assert [line.split(":")[0] for line in screen.shown] == [
        "done",
        "missing",
        "unknown",
    ]


def test_status_leaves_out_what_only_helps_the_setup() -> None:
    screen = FakeScreen()
    assert show_status([Work(only_in_setup=True).step()], screen)
    assert screen.shown == []
