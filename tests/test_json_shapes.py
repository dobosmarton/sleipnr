"""Offline tests of the checks on JSON from outside."""

import pytest
from lib.json_shapes import ShapeError, as_object, as_texts


def test_the_right_shapes_pass() -> None:
    assert as_object({"a": 1}) == {"a": 1}
    assert as_texts(["a", 1]) == ("a", "1")


@pytest.mark.parametrize("value", [None, "text", 1, ["a"]])
def test_no_object(value: object) -> None:
    with pytest.raises(ShapeError):
        as_object(value)


@pytest.mark.parametrize("value", [None, "text", 1, {"a": 1}])
def test_no_list(value: object) -> None:
    with pytest.raises(ShapeError):
        as_texts(value)
