"""Starts one paused server, and can do nothing else. It runs in AWS Lambda.

wake.yaml gets this file as a parameter, so it must stay under 4096 bytes.
"""

import base64
import hashlib
import hmac
import json
import os
import time

import boto3
from botocore.exceptions import ClientError

# A server that is just going to sleep can only be started once it is off.
TRIES = 10
SECONDS_BETWEEN = 5


def answer(status: int, text: str) -> dict[str, object]:
    kind = {"content-type": "text/plain; charset=utf-8"}
    return {"statusCode": status, "headers": kind, "body": text}


def find_caller(event: dict[str, object]) -> str | None:
    """Who called, or None without the right secret. AWS only knows the secret's hash."""
    try:
        body = str(event.get("body") or "")
        text = base64.b64decode(body) if event.get("isBase64Encoded") else body
        sent = json.loads(text)
        given = hashlib.sha256(sent["secret"].encode()).hexdigest()
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not hmac.compare_digest(given, os.environ["SECRET_HASH"]):
        return None
    caller = sent.get("from")
    return caller if caller in ("Mac", "iPhone") else "Something"


def start(instance: str) -> str:
    """Start the server and return the state it was in."""
    ec2 = boto3.client("ec2")
    for remaining in reversed(range(TRIES)):
        try:
            started = ec2.start_instances(InstanceIds=[instance])
            return str(started["StartingInstances"][0]["PreviousState"]["Name"])
        except ClientError as error:
            stopping = error.response["Error"]["Code"] == "IncorrectInstanceState"
            if not stopping or not remaining:
                raise
        time.sleep(SECONDS_BETWEEN)
    raise AssertionError("not reachable")


def handler(event: dict[str, object], _context: object) -> dict[str, object]:
    caller = find_caller(event)
    if caller is None:
        return answer(403, "Refused.")
    name = os.environ["SERVER_NAME"]
    try:
        before = start(os.environ["INSTANCE_ID"])
    except ClientError as error:
        code = error.response["Error"]["Code"]
        print(f"{caller} called. AWS did not start {name}: {code}")
        return answer(502, f"AWS could not start {name}: {code}")
    print(f"{caller} called. {name} was {before}.")
    if before == "running":
        return answer(200, f"{name} is already awake.")
    return answer(200, f"{name} is waking up.")
