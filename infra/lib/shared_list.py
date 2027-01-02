"""The list of what a project shares, as its server has to know it."""

import json

from lib.server_config import Server
from lib.sources import folder_name


def shared_list(server: Server, project: str) -> str:
    """share.sh saves it there, and internal/sharing reads it."""
    folders = {
        folder_name(source): {
            "to_server": source.shared.to_server,
            "both_ways": source.shared.both_ways,
        }
        for source in server.sharing(project)
    }
    return json.dumps(folders)
