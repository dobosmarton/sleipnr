"""Checks the parts of setup.sh whose mistakes the server would ignore without a word."""

from pathlib import Path

from fakes import INFRA
from gatekeeper.settings import read_settings

SETUP = (INFRA / "scripts/setup.sh").read_text()


def written_to(place: str) -> list[str]:
    """The lines that setup.sh writes to a file."""
    _, _, after = SETUP.partition(f'cat > "{place}" << ')
    end, _, rest = after.partition("\n")
    return rest.partition(f"\n{end}\n")[0].splitlines()


GATEKEEPER = written_to("/etc/systemd/system/$unit@.service")


def test_every_rule_for_dbus_names_an_interface() -> None:
    """D-Bus ignores the whole file if a rule names a member but no interface."""
    rules = [line for line in SETUP.splitlines() if "<deny " in line]
    assert rules
    assert all("send_interface=" in rule for rule in rules)


def test_projects_get_name_servers_from_a_folder() -> None:
    """The server replaces the file itself after a start, which would undo ours."""
    network = written_to("/etc/systemd/system/$unit.d/sleipnr-network.conf")
    (line,) = [line for line in network if line.startswith("BindReadOnly")]
    assert line.endswith(":/run/systemd/resolve")


def test_the_servers_tailscale_is_closed_before_a_project_exists() -> None:
    """The setting alone only works from the next start, so a new server had it open."""
    assert "RuntimeDirectoryMode=0700" in SETUP
    networks = SETUP.partition("install_networks() {")[2].partition("\n}\n")[0]
    assert "chmod 0700 /run/tailscale" in networks
    main = SETUP.partition("main() {")[2]
    assert main.index("install_networks") < main.index("add_project")


def test_the_gatekeeper_sees_only_what_is_listed() -> None:
    """It may read every file that it sees, so the list must never have the disk itself."""
    seen = {
        path.removeprefix("-").partition(":")[0]
        for line in GATEKEEPER
        if line.startswith(("BindPaths=", "BindReadOnlyPaths="))
        for path in line.partition("=")[2].split()
    }
    assert "TemporaryFileSystem=/:ro" in GATEKEEPER
    assert {path for path in seen if path.startswith("/dev")} == {
        "/dev/null",
        "/dev/urandom",
    }
    too_much = {
        "/",
        "/etc",
        "/etc/ssl",
        "/etc/sleipnr",
        "/home",
        "/proc",
        "/run",
        "/var",
    }
    assert not seen & too_much


def test_the_gatekeeper_asks_a_name_server_that_it_reaches() -> None:
    """systemd follows links, so the server's resolv.conf would bring its localhost."""
    name_servers = [
        path
        for line in GATEKEEPER
        if line.startswith("BindReadOnlyPaths=")
        for path in line.partition("=")[2].split()
        if "resolv" in path
    ]
    assert name_servers == ["/etc/sleipnr/resolve/stub-resolv.conf:/etc/resolv.conf"]
    address = "169.254.169.253"
    assert (
        f"echo 'nameserver {address}' > /etc/sleipnr/resolve/stub-resolv.conf" in SETUP
    )
    assert f"IPAddressAllow={address}" in GATEKEEPER


def test_the_gatekeeper_has_no_way_around_the_list() -> None:
    assert "DevicePolicy=closed" in GATEKEEPER
    assert "SystemCallFilter=~open_by_handle_at" in GATEKEEPER
    assert "CapabilityBoundingSet=CAP_DAC_READ_SEARCH" in GATEKEEPER


def test_the_gatekeeper_understands_its_settings(tmp_path: Path) -> None:
    file = tmp_path / "settings.json"
    file.write_text("\n".join(written_to("$settings/settings.json")))
    settings = read_settings(file)
    assert settings.github == "https://github.com"
    assert settings.repositories == {}
