"""Checks that something read as JSON has the shape that the code expects.

setup.sh also installs this file on the server, so it needs nothing but Python itself.
"""


class ShapeError(ValueError):
    """The JSON is valid, but it is something else than expected."""


def as_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ShapeError("This is not an object.")
    return {str(key): one for key, one in value.items()}


def as_objects(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise ShapeError("This is not a list.")
    return [as_object(one) for one in value]


def as_texts(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ShapeError("This is not a list.")
    return tuple(str(one) for one in value)


def text_in(source: dict[str, object], name: str) -> str:
    value = source.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ShapeError(f"{name} is missing, or it is not a text.")
    return value


def number_in(source: dict[str, object], name: str) -> int:
    value = source.get(name)
    # To Python, true is a number too.
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ShapeError(f"{name} is missing, or it is not a number above 0.")
    return value


def yes_or_no_in(source: dict[str, object], name: str, *, default: bool) -> bool:
    value = source.get(name, default)
    if not isinstance(value, bool):
        raise ShapeError(f"{name} has to be true or false.")
    return value


def look_up(source: object, *names: str) -> object:
    """What is at the end of this way. None if it stops somewhere before."""
    for name in names:
        source = source.get(name) if isinstance(source, dict) else None
    return source
