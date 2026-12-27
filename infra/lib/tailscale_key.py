"""Making the wizard's own limited key, with an access token that you lend it for a moment.

The access token can do everything that you can. So it is only kept in memory, and deleted at
Tailscale as soon as the limited key is there.
"""

import re
from typing import Final

from pydantic import SecretStr

from lib.devices import SERVER_TAG
from lib.tailscale_api import (
    RIGHTS,
    ApiError,
    KeyRefusedError,
    NewKey,
    Send,
    TailnetApi,
    send_https,
)

# The middle part is the token's ID.
ACCESS_TOKEN: Final = re.compile(r"tskey-api-([A-Za-z0-9]+)-[A-Za-z0-9]+")
# Tailscale wants the last one together with policy_file.
SCOPES: Final = (*RIGHTS, "devices:posture_attributes")


class LentAccess:
    """Your access token. Call give_back when done, also after an error."""

    def __init__(self, token: SecretStr, send: Send = send_https) -> None:
        found = ACCESS_TOKEN.fullmatch(token.get_secret_value())
        if found is None:
            raise ApiError("That is not an access token. It starts with tskey-api-.")
        self._id = found[1]
        self._api = TailnetApi(send, token, frozenset(RIGHTS))

    def has_tag(self) -> bool:
        return SERVER_TAG in self._tag_owners(self._api.read().policy)

    def add_tag(self, owner: str) -> None:
        """The key is tied to this tag, so it must be there first. It opens nothing."""
        state = self._api.read()
        if not isinstance(state.policy, dict) or state.etag is None:
            raise ApiError("Tailscale sent no rules. Nothing was changed.")
        owners = {**self._tag_owners(state.policy), SERVER_TAG: [owner]}
        self._api.write_policy({**state.policy, "tagOwners": owners}, state.etag)

    @staticmethod
    def _tag_owners(policy: object) -> dict[str, object]:
        owners = policy.get("tagOwners") if isinstance(policy, dict) else None
        return owners if isinstance(owners, dict) else {}

    def create_key(self, description: str) -> NewKey:
        return self._api.create_key(description, SCOPES, [SERVER_TAG])

    def delete_key(self, key: NewKey) -> None:
        self._api.delete_key(key.id)

    def delete_older(self, key: NewKey, description: str) -> bool:
        """Your keys with the same description, from earlier runs. Were there any?"""
        older = [
            listed
            for listed in self._api.list_keys()
            if listed.kind == "client"
            and listed.description == description
            and listed.id != key.id
        ]
        for listed in older:
            self._api.delete_key(listed.id)
        return bool(older)

    def give_back(self) -> bool:
        """Delete the access token. False if you have to do that yourself."""
        try:
            self._api.delete_key(self._id)
        except KeyRefusedError:
            return True  # it was no longer valid anyway
        except ApiError:
            return False
        return True
