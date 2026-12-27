"""Offline tests of the drafts that show what AWS would change, and of its errors."""

import json
import subprocess
from collections.abc import Sequence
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
    delete_stack,
    deploy_template,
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


class TestFailures:
    """The aws command only says that it failed. The reasons are in the stack's events."""

    failed = "Waiter StackDeleteComplete failed: matched DELETE_FAILED"

    def answer(self, arguments: Sequence[str]) -> str:
        if "wait" in arguments:
            raise AwsError(self.failed)
        if "describe-stack-events" not in arguments:
            return ""
        newest_first = [
            ("DELETE_FAILED", "The token is invalid"),
            ("DELETE_FAILED", "The token is invalid"),
            ("DELETE_IN_PROGRESS", None),
            ("DELETE_IN_PROGRESS", "User Initiated"),
            ("DELETE_FAILED", "An older reason"),
        ]
        events = [
            {"ResourceStatus": status, "ResourceStatusReason": reason}
            for status, reason in newest_first
        ]
        return json.dumps({"StackEvents": events})

    def test_the_reason_of_the_last_try_is_shown_once(self) -> None:
        with pytest.raises(AwsError) as caught:
            delete_stack(self.answer, "wake-dev1")
        assert str(caught.value) == "wake-dev1: The token is invalid"

    def test_an_error_with_a_reason_stays_as_it_is(self) -> None:
        def refuse(_arguments: Sequence[str]) -> str:
            raise AwsError("Access Denied")

        with pytest.raises(AwsError, match=r"^Access Denied$"):
            delete_stack(refuse, "wake-dev1")

    def test_an_empty_stack_of_a_failed_try_makes_room(self) -> None:
        asked: list[str] = []

        def answer(arguments: Sequence[str]) -> str:
            asked.append(arguments[1])
            stack = {"StackStatus": "ROLLBACK_COMPLETE"}
            return json.dumps({"Stacks": [stack]})

        template = Template("wake-dev1", "wake.yaml", {}, "dev1")
        deploy_template(answer, template)
        assert asked == ["describe-stacks", "delete-stack", "wait", "deploy"]
