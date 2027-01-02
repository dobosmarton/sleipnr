"""Tests of the config about a tailnet, which two languages read."""

import json
from pathlib import Path

import pytest
from fakes import INFRA, config_with
from lib import mac_program
from lib.common import ConfigError
from lib.config_files import ConfigFiles

EXAMPLE = json.loads((INFRA / "tailnet.example.json").read_text())


def is_valid_here(files: ConfigFiles) -> bool:
    try:
        files.tailnet()
    except ConfigError:
        return False
    return True


def is_valid_there(files: ConfigFiles) -> bool:
    shown = mac_program.run("tailnet", "show", str(files.server_path))
    assert shown.returncode == 0 or "is not valid" in shown.stderr
    return shown.returncode == 0


@pytest.mark.parametrize(
    ("change", "is_valid"),
    [
        ({}, True),
        ({"projects": {}}, True),
        ({"projects": {"p1": "100.127.255.254", "p12": ""}}, True),
        ({"tested_file_accounts": ["p1"]}, True),
        ({"mac": "192.168.1.5"}, False),
        ({"mac": "100.200.0.1"}, False),
        ({"mac": "100.64.0.01"}, False),
        ({"mac": ""}, False),
        ({"mac": "100.64.0.2"}, False),
        ({"projects": {"p1": "100.64.0.1"}}, False),
        ({"projects": {"my-client": ""}}, False),
        ({"projects": {"p0": ""}}, False),
        ({"projects": None}, False),
        ({"tested_file_accounts": ["ubuntu"]}, False),
        ({"keychain": ""}, False),
        ({"login": ""}, False),
        ({"extra": 1}, False),
    ],
)
def test_both_languages_take_the_same(
    tmp_path: Path, change: dict[str, object], is_valid: bool
) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.tailnet_path.write_text(json.dumps({**EXAMPLE, **change}))
    assert (is_valid_here(files), is_valid_there(files)) == (is_valid, is_valid)


def test_the_program_reads_what_the_wizard_saves(tmp_path: Path) -> None:
    files = ConfigFiles("dev1", tmp_path)
    files.save_tailnet(config_with(2))
    shown = json.loads(
        mac_program.run("tailnet", "show", str(files.server_path)).stdout
    )
    assert shown["hosts"]["p2"] == config_with(2).projects["p2"]
