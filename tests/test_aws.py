"""Offline tests of the drafts that show what AWS would change, and of its errors."""

import json
import subprocess
from dataclasses import replace

import pytest
from fakes import DEV1, INFRA, LINK, FakeAws
from lib import servers
from lib.aws import (
    Aws,
    AwsError,
    RunAws,
    Stacks,
    Template,
    find_stack,
    matches_code,
)
from lib.common import InfraError, parse


class TestPlan:
    def test_no_change_is_not_an_error(self) -> None:
        assert servers.plan(FakeAws(), DEV1) == []

    def test_any_other_failure_is_an_error(self) -> None:
        aws = FakeAws(reason="Template error")
        with pytest.raises(AwsError, match="Template error"):
            servers.plan(aws, DEV1)

    def test_a_replacement_is_pointed_out(self) -> None:
        (change,) = servers.plan(FakeAws(replacement="True"), DEV1)
        assert "its data is lost" in str(change)

    @pytest.mark.parametrize("replacement", [None, "False"])
    def test_only_its_own_draft_is_deleted(self, replacement: str | None) -> None:
        aws = FakeAws(replacement=replacement)
        servers.plan(aws, DEV1)
        assert aws.drafts == {"made-by-someone-else"}

    @pytest.mark.parametrize("exists", [True, False])
    def test_an_existing_stack_is_never_deleted(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        servers.plan(aws, DEV1)
        assert ("delete-stack" in aws.asked) is not exists


class TestErrors:
    def test_errors_hide_the_account_number(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        failed = subprocess.CompletedProcess[str]([], 1, "", "role 000000000000 denied")
        monkeypatch.setattr(subprocess, "run", lambda *_args, **_options: failed)
        with pytest.raises(AwsError, match="role <account> denied"):
            Aws("profile", "eu-north-1")(["sts", "get-caller-identity"])

    def test_an_unreadable_answer_is_not_shown(self) -> None:
        with pytest.raises(InfraError) as caught:
            parse(Stacks, f'{{"text": "{LINK}"}}')
        assert LINK not in str(caught.value)


class TestMatchesCode:
    template = Template("wake-dev1", "wake.yaml", {"Name": "dev1"}, "dev1")

    def answer(self, text: str, name: str, status: str) -> RunAws:
        values = [
            {"ParameterKey": "Name", "ParameterValue": name},
            {"ParameterKey": "HasADefault", "ParameterValue": "from the template"},
        ]
        stack = {"StackStatus": status, "Parameters": values}
        answers = {
            "describe-stacks": {"Stacks": [stack]},
            "get-template": {"TemplateBody": text},
        }
        return lambda arguments: json.dumps(answers[arguments[1]])

    @pytest.mark.parametrize(
        ("extra", "name", "status", "matches"),
        [
            ("", "dev1", "CREATE_COMPLETE", True),
            ("# older\n", "dev1", "CREATE_COMPLETE", False),
            ("", "dev2", "CREATE_COMPLETE", False),
            ("", "dev1", "CREATE_FAILED", False),
            ("", "dev1", "UPDATE_IN_PROGRESS", False),
        ],
        ids=["same", "other text", "other value", "failed", "busy"],
    )
    def test_text_values_and_status_count(
        self, extra: str, name: str, status: str, matches: bool
    ) -> None:
        text = extra + (INFRA / "aws/wake.yaml").read_text()
        assert matches_code(self.answer(text, name, status), self.template) is matches

    def test_a_value_may_lose_its_last_line_break(self) -> None:
        """AWS drops it, so code that ends with one would look old forever."""
        template = replace(self.template, values={"Name": "print(1)\n"})
        text = (INFRA / "aws/wake.yaml").read_text()
        aws = self.answer(text, "print(1)", "CREATE_COMPLETE")
        assert matches_code(aws, template)

    def test_a_stack_that_only_holds_a_draft_does_not_exist(self) -> None:
        aws = self.answer("", "dev1", "REVIEW_IN_PROGRESS")
        assert find_stack(aws, "wake-dev1") is None
