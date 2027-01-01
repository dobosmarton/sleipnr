"""Checks that something read as JSON has the shape that the code expects.

The setup also installs this file on the server, so it needs nothing but Python itself.
"""


class ShapeError(ValueError):
    """The JSON is valid, but it is something else than expected."""


def as_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ShapeError("This is not an object.")
    return {str(key): one for key, one in value.items()}


def as_texts(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ShapeError("This is not a list.")
    return tuple(str(one) for one in value)
