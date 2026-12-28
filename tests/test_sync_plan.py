"""Offline tests of what happens to one file."""

from hypothesis import given
from hypothesis import strategies as st
from lib.shared_folder import UNSETTLED
from lib.sync_plan import Act, decide, decide_one_way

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
def test_a_key_never_changes_on_this_mac(
    here: str | None, there: str | None, before: str | None
) -> None:
    act = decide_one_way(here, there, before)
    assert act not in (*LOSES_THE_FILE_HERE, Act.SEND_AND_KEEP_OTHER)


@given(one=contents, before=contents)
def test_a_half_written_file_is_left_alone(one: str | None, before: str | None) -> None:
    for how in (decide, decide_one_way):
        assert how(UNSETTLED, one, before) is Act.WAIT
        assert how(one, UNSETTLED, before) is Act.WAIT
