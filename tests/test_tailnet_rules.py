"""Offline tests of the tailnet's config file and its rules."""

import json
from pathlib import Path

import pytest
from fakes import INFRA, config_with
from hypothesis import given
from hypothesis import strategies as st
from lib.common import ConfigError
from lib.tailnet_rules import Policy, build_policy, load_config

EXAMPLE = INFRA / "tailnet.example.json"


def is_allowed(policy: Policy, source: str, target: str) -> bool:
    """A small model of Tailscale's rules: whatever no grant lists is blocked."""
    device, port = target.rsplit(":", 1)
    return any(
        source in grant["src"]
        and device in grant["dst"]
        and f"tcp:{port}" in grant["ip"]
        for grant in policy["grants"]
    )


def own_tests_pass(policy: Policy) -> bool:
    return all(
        all(is_allowed(policy, test["src"], to) for to in test.get("accept", []))
        and not any(is_allowed(policy, test["src"], to) for to in test.get("deny", []))
        for test in policy["tests"]
    )


class TestPolicy:
    @given(count=st.integers(min_value=0, max_value=12))
    def test_own_tests_pass(self, count: int) -> None:
        assert own_tests_pass(build_policy(config_with(count)))

    @given(count=st.integers(min_value=0, max_value=12))
    def test_only_the_mac_and_phone_start_connections(self, count: int) -> None:
        grants = build_policy(config_with(count))["grants"]
        assert {source for grant in grants for source in grant["src"]} <= {
            "mac",
            "phone",
        }

    @given(count=st.integers(min_value=2, max_value=12), data=st.data())
    def test_a_rule_between_two_projects_is_caught(
        self, count: int, data: st.DataObject
    ) -> None:
        names = st.sampled_from([f"p{n}" for n in range(1, count + 1)])
        source, target = data.draw(st.lists(names, min_size=2, max_size=2, unique=True))
        policy = build_policy(config_with(count))
        policy["grants"].append({"src": [source], "dst": [target], "ip": ["tcp:443"]})
        assert not own_tests_pass(policy)

    @pytest.mark.parametrize("target", ["mac:22", "phone:443", "p1:443"])
    def test_a_rule_from_the_server_is_caught(self, target: str) -> None:
        device, port = target.split(":")
        policy = build_policy(config_with(1))
        policy["grants"].append(
            {"src": ["tag:server"], "dst": [device], "ip": [f"tcp:{port}"]}
        )
        assert not own_tests_pass(policy)

    def test_a_project_without_an_address_gets_an_account_but_no_access(self) -> None:
        policy = build_policy(config_with(0))
        assert policy["ssh"][0]["users"] == ["ubuntu", "p1", "p1-files"]
        assert set(policy["hosts"]) == {"mac", "phone"}
        assert [grant["dst"] for grant in policy["grants"]] == [["tag:server"]]


class TestFileAccounts:
    def test_until_it_is_tested_it_needs_your_confirmation(self) -> None:
        (rule,) = build_policy(config_with(1))["ssh"]
        assert rule["action"] == "check"
        assert {"p1-files", "p2-files"} <= set(rule["users"])

    def test_only_the_tested_one_works_without(self) -> None:
        tested = config_with(1).model_copy(update={"tested_file_accounts": ["p1"]})
        policy = build_policy(tested)
        check, accept = policy["ssh"]
        assert (accept["action"], accept["users"]) == ("accept", ["p1-files"])
        assert check["users"] == ["ubuntu", "p1", "p2", "p2-files"]
        (test,) = policy["sshTests"]
        assert test["accept"] == ["p1-files"]
        assert test["check"] == check["users"]


class TestConfig:
    def test_the_example_is_valid(self) -> None:
        assert load_config(EXAMPLE).projects == {"p1": "", "p2": ""}

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"mac": "192.168.1.5"}, "not a Tailscale address"),
            ({"mac": "100.200.0.1"}, "not a Tailscale address"),
            ({"mac": ""}, "mac"),
            ({"mac": "100.64.0.2"}, "same address"),
            ({"projects": {"p1": "100.64.0.1"}}, "same address"),
            ({"projects": {"my-client": ""}}, "my-client"),
            ({"projects": {"p0": ""}}, "p0"),
            ({"extra": 1}, "extra"),
        ],
    )
    def test_a_wrong_value_is_refused(
        self, tmp_path: Path, change: dict[str, object], message: str
    ) -> None:
        path = tmp_path / "tailnet.json"
        path.write_text(json.dumps({**json.loads(EXAMPLE.read_text()), **change}))
        with pytest.raises(ConfigError, match=message):
            load_config(path)

    def test_broken_json_and_a_missing_file_are_refused(self, tmp_path: Path) -> None:
        path = tmp_path / "tailnet.json"
        with pytest.raises(ConfigError, match="Cannot read"):
            load_config(path)
        path.write_text("{")
        with pytest.raises(ConfigError, match="not valid"):
            load_config(path)
