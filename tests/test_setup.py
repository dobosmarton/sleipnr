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


def test_the_servers_tailscale_is_closed_before_a_project_exists() -> None:
    """The setting alone only works from the next start, so a new server had it open."""
    assert "RuntimeDirectoryMode=0700" in SETUP
    networks = SETUP.partition("install_networks() {")[2].partition("\n}\n")[0]
    assert "chmod 0700 /run/tailscale" in networks
    main = SETUP.partition("main() {")[2]
    assert main.index("install_networks") < main.index("add_project")
