"""The list of what a project shares. share.sh saves it, and only the admin can change it.

The setup also installs this file on the server, so it needs nothing but Python itself.
"""

import json
from pathlib import Path

from lib.json_shapes import as_object, as_texts
from lib.shared_folder import Shared


def read_list(path: Path) -> dict[str, Shared]:
    """For each folder in ~/work of the project."""
    if not path.exists():
        return {}
    folders = as_object(json.loads(path.read_text()))
    return {name: _shared_in(as_object(lists)) for name, lists in folders.items()}


def _shared_in(lists: dict[str, object]) -> Shared:
    return Shared(
        to_server=as_texts(lists["to_server"]), both_ways=as_texts(lists["both_ways"])
    )
