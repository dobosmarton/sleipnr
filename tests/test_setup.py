"""Checks the parts of setup.sh whose mistakes the server would ignore without a word."""

from fakes import INFRA

SETUP = (INFRA / "scripts/setup.sh").read_text()


def test_every_rule_for_dbus_names_an_interface() -> None:
    """D-Bus ignores the whole file if a rule names a member but no interface."""
    rules = [line for line in SETUP.splitlines() if "<deny " in line]
    assert rules
    assert all("send_interface=" in rule for rule in rules)


def test_projects_get_name_servers_from_a_folder() -> None:
    """The server replaces the file itself after a start, which would undo ours."""
    (line,) = [line for line in SETUP.splitlines() if line.startswith("BindReadOnly")]
    assert line.endswith(":/run/systemd/resolve")
