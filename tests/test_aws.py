"""Offline tests of the drafts that show what AWS would change, and of its errors."""

import subprocess

import pytest
import server
from fakes import DEV1, LINK, FakeAws
from lib.aws import Aws, AwsError, Stacks
from lib.common import InfraError, parse


class TestPlan:
    def test_no_change_is_not_an_error(self) -> None:
        assert server.plan(FakeAws(), DEV1) == []

    def test_any_other_failure_is_an_error(self) -> None:
        aws = FakeAws(reason="Template error")
        with pytest.raises(AwsError, match="Template error"):
            server.plan(aws, DEV1)

    def test_a_replacement_is_pointed_out(self) -> None:
        (change,) = server.plan(FakeAws(replacement="True"), DEV1)
        assert "its data is lost" in str(change)

    @pytest.mark.parametrize("replacement", [None, "False"])
    def test_only_its_own_draft_is_deleted(self, replacement: str | None) -> None:
        aws = FakeAws(replacement=replacement)
        server.plan(aws, DEV1)
        assert aws.drafts == {"made-by-someone-else"}

    @pytest.mark.parametrize("exists", [True, False])
    def test_an_existing_stack_is_never_deleted(self, exists: bool) -> None:
        aws = FakeAws(exists=exists, replacement="False")
        server.plan(aws, DEV1)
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
