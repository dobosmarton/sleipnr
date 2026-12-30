"""Offline tests of what happens to one file."""

from hypothesis import assume, given
from hypothesis import strategies as st
from lib.shared_folder import UNSETTLED
from lib.sync_plan import Act, decide, decide_copy, decide_one_way

contents = st.sampled_from([None, "a", "b", "c", UNSETTLED])
LOSES_THE_FILE_HERE = (Act.FETCH, Act.DELETE_HERE)


@given(here=contents, there=contents, before=contents)
def test_your_own_changes_are_never_overwritten(
    here: str | None, there: str | None, before: str | None
) -> None:
    act = decide(here, there, before)
    if act in LOSES_THE_FILE_HERE and here is not None:
        assert here == before


@given(here=contents, there=contents, before=contents)
def test_the_agents_changes_are_kept_somewhere(
    here: str | None, there: str | None, before: str | None
) -> None:
    act = decide(here, there, before)
    if act in (Act.SEND, Act.DELETE_THERE) and there is not None:
        assert there == before


@given(here=contents, there=contents, before=contents)
def test_what_goes_one_way_never_changes_on_this_mac(
    here: str | None, there: str | None, before: str | None
) -> None:
    for how in (decide_one_way, decide_copy):
        act = how(here, there, before)
        assert act not in (*LOSES_THE_FILE_HERE, Act.SEND_AND_KEEP_OTHER)


@given(there=contents, before=contents)
def test_an_agent_keeps_its_copy_until_yours_changes(
    there: str | None, before: str | None
) -> None:
    act = decide_copy(before, there, before)
    if there is None:
        assert act in (Act.SAME, Act.SEND, Act.WAIT)
    else:
        assert act is not Act.SEND


@given(here=contents, there=contents, before=contents)
def test_a_new_version_replaces_every_copy(
    here: str | None, there: str | None, before: str | None
) -> None:
    assume(here not in (None, UNSETTLED, before, there) and there != UNSETTLED)
    assert decide_copy(here, there, before) is Act.SEND


@given(one=contents, before=contents)
def test_a_half_written_file_is_left_alone(one: str | None, before: str | None) -> None:
    for how in (decide, decide_one_way, decide_copy):
        assert how(UNSETTLED, one, before) is Act.WAIT
        assert how(one, UNSETTLED, before) is Act.WAIT
