"""Offline tests of the checks on JSON from outside."""

import pytest
from lib.json_shapes import (
    ShapeError,
    as_object,
    as_objects,
    as_texts,
    look_up,
    number_in,
    text_in,
    yes_or_no_in,
)


def test_the_right_shapes_pass() -> None:
    assert as_object({"a": 1}) == {"a": 1}
    assert as_objects([{"a": 1}, {}]) == [{"a": 1}, {}]
    assert as_texts(["a", 1]) == ("a", "1")
    assert text_in({"a": " b\n"}, "a") == " b\n"
    assert number_in({"a": 1}, "a") == 1


@pytest.mark.parametrize("value", [None, "text", 1, ["a"]])
def test_no_object(value: object) -> None:
    with pytest.raises(ShapeError):
        as_object(value)


@pytest.mark.parametrize("value", [None, "text", 1, {"a": 1}])
def test_no_list(value: object) -> None:
    with pytest.raises(ShapeError):
        as_texts(value)
    with pytest.raises(ShapeError):
        as_objects(value)


@pytest.mark.parametrize("value", [None, "", " \n", 1, ["a"]])
def test_no_text(value: object) -> None:
    with pytest.raises(ShapeError, match="name"):
        text_in({"name": value}, "name")


@pytest.mark.parametrize("value", [None, "1", 0, -1, 1.5, True])
def test_no_number(value: object) -> None:
    with pytest.raises(ShapeError, match="name"):
        number_in({"name": value}, "name")


def test_yes_or_no() -> None:
    assert yes_or_no_in({"a": False}, "a", default=True) is False
    assert yes_or_no_in({}, "a", default=True) is True


@pytest.mark.parametrize("value", [None, "false", 0])
def test_neither_yes_nor_no(value: object) -> None:
    with pytest.raises(ShapeError, match="name"):
        yes_or_no_in({"name": value}, "name", default=True)


def test_looking_deep_never_fails() -> None:
    assert look_up({"a": {"b": 1}}, "a", "b") == 1
    assert look_up({"a": None}, "a", "b") is None
    assert look_up(["a"], "a") is None
