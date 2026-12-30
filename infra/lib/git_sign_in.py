"""How Git gets the sign-in for one repository on GitHub, without saving it anywhere.

The gatekeeper on the server also uses this file, so it needs nothing but Python itself.
"""

from typing import Final

HOST: Final = "github.com"
# Git asks this program for the sign-in. The token itself isn't in the command.
TOKEN: Final = "SLEIPNR_GITHUB_TOKEN"
ANSWER: Final = f'!f() {{ echo username=x-access-token; echo "password=${TOKEN}"; }}; f'


def environment_for(repository: str, address: str, token: str) -> dict[str, str]:
    """The environment in which Git opens this one address with this token.

    It counts more than what is set for the account that runs Git: another sign-in, an SSH
    key, or a rule that changes addresses.
    """
    settings = {
        f"url.https://{HOST}/{repository}.git.insteadOf": address,
        # Empty means: forget every program that was set to answer before.
        "credential.helper": "",
        f"credential.https://{HOST}.helper": ANSWER,
    }
    environment = {TOKEN: token, "GIT_CONFIG_COUNT": str(len(settings))}
    for number, (key, value) in enumerate(settings.items()):
        environment[f"GIT_CONFIG_KEY_{number}"] = key
        environment[f"GIT_CONFIG_VALUE_{number}"] = value
    return environment
