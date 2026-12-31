"""Steps in the AWS account: signing in, and the two limited roles."""

import subprocess
from functools import partial
from typing import Final

from lib.aws import (
    Aws,
    AwsError,
    Template,
    deploy_template,
    matches_code,
    role_arn,
)
from lib.common import parse, wait_until
from lib.step import NotYetError, Step
from pydantic import BaseModel, Field

from steps.context import Context, sign_in

ACCESS: Final = Template(
    stack="access-sleipnr",
    file="access.yaml",
    values={},
    server="access",
    makes_roles=True,
)
DEPLOY_ROLE: Final = "sleipnr-deploy"
# AWS answers questions about the account's plan in this region only.
ACCOUNT_REGION: Final = "us-east-1"
AWS_SETTINGS: Final = "https://settings.aws.com/"


class AccountPlan(BaseModel):
    kind: str = Field(alias="accountPlanType")


def is_signed_in(aws: Aws) -> bool:
    try:
        aws(["sts", "get-caller-identity"])
    except AwsError:
        return False
    return True


def sign_in_if_needed(context: Context) -> None:
    if not is_signed_in(context.admin()):
        sign_in(context.admin())


def is_on_free_plan(aws: Aws) -> bool:
    """Older accounts have no such plan, and AWS answers with an error."""
    try:
        text = Aws(aws.profile, ACCOUNT_REGION)(["freetier", "get-account-plan-state"])
    except AwsError:
        return False
    return parse(AccountPlan, text).kind == "FREE"


def check_sign_in(context: Context) -> str:
    if not is_signed_in(context.admin()):
        raise NotYetError("You are not signed in to AWS.")
    if is_on_free_plan(context.admin()):
        raise NotYetError("The account is on the free plan, without such servers.")
    return "signed in, and the account can run this server"


def do_sign_in(context: Context) -> None:
    if not is_signed_in(context.admin()):
        context.screen.your_turn(
            "Sign in on the page that opens. If you have no account, create one there, "
            "on the paid plan and with a spend limit above the server's price."
        )
        sign_in(context.admin())
    if is_signed_in(context.admin()) and is_on_free_plan(context.admin()):
        context.screen.open_page(AWS_SETTINGS)
        context.screen.wait_for_enter("Change to the paid plan there.")


def read_setting(profile: str, name: str) -> str:
    done = subprocess.run(
        ["aws", "configure", "get", name, "--profile", profile],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip()


def profile_settings(context: Context) -> dict[str, str]:
    """The limited sign-in: your own one, but working as the deploy role."""
    server = context.server()
    return {
        "role_arn": role_arn(context.admin(), DEPLOY_ROLE),
        "source_profile": server.admin_profile,
        "region": server.region,
    }


def check_roles(context: Context) -> str:
    if not matches_code(context.admin(), ACCESS):
        raise NotYetError("AWS doesn't have the roles yet, or has an older version.")
    profile = context.server().profile
    wanted = profile_settings(context)
    if any(read_setting(profile, name) != value for name, value in wanted.items()):
        raise NotYetError("This Mac doesn't use the limited role yet.")
    if not is_signed_in(context.aws()):
        raise NotYetError("The limited role doesn't work yet.")
    return "the daily work uses a limited role"


def make_roles(context: Context) -> None:
    context.with_new_sign_in(lambda: deploy_template(context.admin(), ACCESS))
    profile = context.server().profile
    for name, value in profile_settings(context).items():
        subprocess.run(
            ["aws", "configure", "set", name, value, "--profile", profile], check=True
        )
    # A new role takes a few seconds to work everywhere in AWS.
    wait_until("AWS to accept the role", partial(is_signed_in, context.aws()))


def steps(context: Context) -> list[Step]:
    return [
        Step(
            "AWS sign-in",
            "The server runs in your own AWS account.",
            partial(check_sign_in, context),
            partial(do_sign_in, context),
        ),
        Step(
            "AWS roles",
            "Two limited roles do the daily work, so your full sign-in stays out of it.",
            partial(check_roles, context),
            partial(make_roles, context),
        ),
    ]
