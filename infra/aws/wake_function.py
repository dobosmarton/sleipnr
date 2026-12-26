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


def is_allowed(event: dict[str, object]) -> bool:
    """AWS only knows the hash of the secret, so nobody can read the secret there."""
    try:
        body = str(event.get("body") or "")
        text = base64.b64decode(body) if event.get("isBase64Encoded") else body
        given = hashlib.sha256(json.loads(text)["secret"].encode()).hexdigest()
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return hmac.compare_digest(given, os.environ["SECRET_HASH"])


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
    if not is_allowed(event):
        return answer(403, "Refused.")
    name = os.environ["SERVER_NAME"]
    try:
        before = start(os.environ["INSTANCE_ID"])
    except ClientError as error:
        code = error.response["Error"]["Code"]
        print(f"AWS did not start {name}: {code}")
        return answer(502, f"AWS could not start {name}: {code}")
    if before == "running":
        return answer(200, f"{name} is already awake.")
    print(f"{name} was {before} and is waking up.")
    return answer(200, f"{name} is waking up.")
