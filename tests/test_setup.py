"""Checks the parts of setup.sh whose mistakes the server would ignore without a word."""

import json
import re
import subprocess
import sys
from pathlib import Path

from fakes import DEV1, INFRA, shell_function
from lib import server_program
from lib.servers import RECEIVE_PROGRAM, SETUP_FOLDER, setup_script

SETUP = (INFRA / "scripts/setup.sh").read_text()


def written_to(place: str) -> list[str]:
    """The lines that setup.sh writes to a file."""
    name = f'"{place}"' if "$" in place else place
    _, _, after = SETUP.partition(f"cat > {name} << ")
    end, _, rest = after.partition("\n")
    text, closed, _ = rest.partition(f"\n{end.strip("'")}\n")
    assert closed, f"setup.sh writes nothing to {place}"
    return text.splitlines()


GATEKEEPER = written_to("/etc/systemd/system/$unit@.service")


def test_the_program_arrives_in_the_folder_of_the_setup(tmp_path: Path) -> None:
    folder = tmp_path / "setup"
    receive = RECEIVE_PROGRAM.replace(SETUP_FOLDER, str(folder))
    subprocess.run(["sh", "-euc", receive], input=b"the program", check=True)
    assert (folder / server_program.NAME).read_bytes() == b"the program"
    assert folder.stat().st_mode & 0o777 == 0o700


def test_the_setup_takes_the_program_from_there() -> None:
    assert f"\n  work={SETUP_FOLDER}\n" in SETUP
    install = shell_function(SETUP, "install_program")
    assert f'install -m 0755 "$work/{server_program.NAME}" ' in install


def test_the_first_and_every_later_program_is_installed(tmp_path: Path) -> None:
    """A new server doesn't have the folder yet."""
    work, library = tmp_path / "work", tmp_path / "library"
    work.mkdir()
    place = library / "sleipnr-server"
    folders = f"library={library} work={work} program={place}"
    install = shell_function(SETUP, "install_program")
    script = f"set -eu\n{folders}\n{install}\ninstall_program"
    for version in ("first", "second"):
        (work / place.name).write_text(version)
        subprocess.run(["bash", "-c", script], check=True)
        assert [file.name for file in library.iterdir()] == [place.name]
        assert place.read_text() == version
        assert place.stat().st_mode & 0o777 == 0o755


def test_the_program_knows_every_part_that_a_script_starts(go_program: Path) -> None:
    """A part with another name would only fail on the server."""
    (place,) = re.findall(r"^program=\$library/(\S+)$", SETUP, re.MULTILINE)
    (library,) = re.findall(r"^library=(\S+)$", SETUP, re.MULTILINE)
    others = "".join(
        (INFRA / "scripts" / name).read_text()
        for name in ("github.sh", "look_at_keys.sh")
    )
    started = {
        *re.findall(r"^ExecStart=\$program (\S+)", SETUP, re.MULTILINE),
        *re.findall(r"^  add_command \S+ (\S+)$", SETUP, re.MULTILINE),
        *re.findall(rf"^ +{re.escape(f'{library}/{place}')} (\S+)", others, re.M),
    }
    assert started == {"gate", "git-remote", "agent-tools", "git-rules", "saved-keys"}
    usage = subprocess.run([go_program], capture_output=True, text=True, check=False)
    assert started <= set(re.findall(r"^  (\S+)", usage.stderr, re.MULTILINE))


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


def test_updates_wait_until_the_setup_is_over() -> None:
    """A new Tailscale would cut off the setup, and only one can install at a time."""
    main = SETUP.partition("\nmain() {")[2]
    assert main.index("keep_updates_waiting") < main.index("install_software")
    keep_waiting = SETUP.partition("keep_updates_waiting() {")[2].partition("\n}\n")[0]
    assert "exec 9> /var/lib/apt/daily_lock" in keep_waiting
    assert "trap 'flock -u 9' EXIT" in keep_waiting
    assert SETUP.count("flock -u") == 1


def test_setup_switches_the_updates_on() -> None:
    assert "\n  install_updates\n" in SETUP.partition("\nmain() {")[2]
    assert "systemctl enable -q --now apt-daily-upgrade.timer" in SETUP


def test_only_tailscale_updates_itself_besides_ubuntu() -> None:
    """Every maker on this list can install programs here as root, at any time."""
    makers = [
        line
        for line in written_to("/etc/apt/apt.conf.d/60sleipnr")
        if line.startswith("Unattended-Upgrade::")
    ]
    assert makers == [
        'Unattended-Upgrade::Origins-Pattern:: "site=pkgs.tailscale.com";'
    ]


def test_updates_fit_into_a_start_that_nobody_uses() -> None:
    timer = written_to("/etc/systemd/system/apt-daily-upgrade.timer.d/sleipnr.conf")
    assert timer == ["[Timer]", "RandomizedDelaySec=5min"]
    unused = re.search(r"UNUSED_MINUTES=(\d+)", SETUP)
    assert unused
    assert int(unused[1]) >= 15


def test_updates_are_looked_for_before_they_are_installed() -> None:
    service = written_to("/etc/systemd/system/apt-daily-upgrade.service.d/sleipnr.conf")
    assert {"Wants=apt-daily.service", "After=apt-daily.service"} <= set(service)


class TestSettingsOfClaude:
    """Runs the Python that setup.sh runs in the home of a project."""

    @staticmethod
    def settings_after_setup(home: Path, before: str | None = None) -> object:
        (home / ".claude").mkdir(exist_ok=True)
        file = home / ".claude/settings.json"
        if before is not None:
            file.write_text(before)
        _, _, after = SETUP.partition("python3 - << 'PYTHON'\n")
        program = after.partition("\nPYTHON\n")[0]
        subprocess.run([sys.executable, "-c", program], cwd=home, check=True)
        return json.loads(file.read_text())

    def test_a_new_project_gets_all_of_them(self, tmp_path: Path) -> None:
        assert self.settings_after_setup(tmp_path) == {
            "disableClaudeAiConnectors": True,
            "permissions": {"allow": ["mcp__sleipnr__*"]},
            "attribution": {"commit": "", "pr": "", "sessionUrl": False},
        }

    def test_what_a_project_chose_stays(self, tmp_path: Path) -> None:
        chosen = {
            "model": "opus",
            "permissions": {"allow": ["Bash(ls:*)"]},
            "attribution": {"commit": "Made with help"},
        }
        assert self.settings_after_setup(tmp_path, json.dumps(chosen)) == {
            "model": "opus",
            "permissions": {"allow": ["Bash(ls:*)", "mcp__sleipnr__*"]},
            "attribution": {"commit": "Made with help"},
            "disableClaudeAiConnectors": True,
        }

    def test_a_second_setup_changes_nothing(self, tmp_path: Path) -> None:
        first = self.settings_after_setup(tmp_path)
        written = (tmp_path / ".claude/settings.json").stat().st_mtime_ns
        assert self.settings_after_setup(tmp_path) == first
        assert (tmp_path / ".claude/settings.json").stat().st_mtime_ns == written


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


def settings_of_the_gatekeeper(banned_words: list[str]) -> str:
    """What the shell makes of the text in setup.sh, with the words from the config."""
    server = DEV1.model_copy(update={"banned_words": {"p1": banned_words}})
    script, _ = setup_script(server)
    # The old bash of macOS has no lists with names. It takes p1 for 0, and that works too.
    (words,) = re.findall(r"^BANNED_WORDS\[p1\]=.*$", script, re.MULTILINE)
    text = "\n".join(written_to("$settings/settings.json"))
    places = "project=p1 settings=/settings state=/state"
    command = f"{words}\n{places}\ncat << JSON\n{text}\nJSON"
    return subprocess.check_output(["bash", "-c", command], text=True)


def test_banned_words_arrive_as_they_are_in_the_config() -> None:
    words = ["robot", "it's $HOME", 'a "b" \\ `c`', "ä"]
    assert json.loads(settings_of_the_gatekeeper(words))["banned_words"] == words


def test_the_gatekeeper_understands_its_settings(
    tmp_path: Path, go_program: Path
) -> None:
    """Nobody has named a repository yet, so there is no key to look at."""
    file = tmp_path / "settings.json"
    file.write_text(settings_of_the_gatekeeper([]))
    assert json.loads(file.read_text())["github"] == "https://github.com"
    look = [str(go_program), "saved-keys", "p1", str(file)]
    done = subprocess.run(look, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
