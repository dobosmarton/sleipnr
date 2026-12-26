"""The iPhone shortcut that wakes all servers, built from code.

It holds no address and no secret: it reads them from the file that phone_list.py writes.
Apple signs it, which sends Apple a copy, so nothing secret may ever be put in it.
"""

import plistlib
import subprocess
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from lib.common import InfraError
from lib.phone_list import FILE_NAME
from lib.progress import working

NAME: Final = "Sleipnr Wake"
# Seen on an iPhone: the first tap after a change still used the old list, and iOS asks once
# for each new address. While it asks, nothing wakes, so this must happen before you need it.
OLD_LIST_HINT: Final = (
    "The first tap can still use an old list. Wait a minute and tap again."
)
SHORTCUTS: Final = "/usr/bin/shortcuts"
SIGN_SECONDS: Final = 60
# How Shortcuts marks the start and end of a block, and "has no value".
START: Final = 0
END: Final = 2
IS_EMPTY: Final = 101
# In a text, this character stands for a value from an earlier action.
PLACEHOLDER: Final = "\ufffc"

type Properties = dict[str, object]


class ShortcutError(InfraError):
    pass


def _new_id() -> str:
    return str(uuid.uuid4()).upper()


def _action(kind: str, **parameters: object) -> Properties:
    return {
        "WFWorkflowActionIdentifier": f"is.workflow.actions.{kind}",
        "WFWorkflowActionParameters": parameters,
    }


def _result_of(action_id: str, name: str) -> Properties:
    return {"Type": "ActionOutput", "OutputUUID": action_id, "OutputName": name}


def _value(source: Properties) -> Properties:
    return {"Value": source, "WFSerializationType": "WFTextTokenAttachment"}


def _text(content: str | Properties) -> Properties:
    value: Properties = {"string": content}
    if not isinstance(content, str):
        value = {
            "string": PLACEHOLDER,
            "attachmentsByRange": {"{0, 1}": content},
        }
    return {"Value": value, "WFSerializationType": "WFTextTokenString"}


def _get(action_id: str, source: Properties, key: str) -> Properties:
    return _action(
        "getvalueforkey",
        UUID=action_id,
        WFInput=_value(source),
        WFDictionaryKey=key,
        WFGetDictionaryValueType="Value",
    )


def _post(address: Properties, fields: dict[str, str | Properties]) -> Properties:
    rows = [
        {"WFItemType": 0, "WFKey": _text(key), "WFValue": _text(value)}
        for key, value in fields.items()
    ]
    return _action(
        "downloadurl",
        UUID=_new_id(),
        Advanced=True,
        ShowHeaders=False,
        WFURL=_text(address),
        WFHTTPMethod="POST",
        WFHTTPBodyType="JSON",
        WFJSONValues={
            "Value": {"WFDictionaryFieldValueItems": rows},
            "WFSerializationType": "WFDictionaryFieldValue",
        },
    )


def actions() -> list[Properties]:
    """Read the list, stop if there is none, and call every server in it."""
    file, content, servers, address, secret = (_new_id() for _ in range(5))
    no_file, each_server = _new_id(), _new_id()
    server: Properties = {"Type": "Variable", "VariableName": "Repeat Item"}
    found = _result_of(file, "File")
    return [
        _action(
            "documentpicker.open",
            UUID=file,
            WFGetFilePath=FILE_NAME,
            WFShowFilePicker=False,
            WFFileErrorIfNotFound=False,
        ),
        _action(
            "conditional",
            GroupingIdentifier=no_file,
            WFControlFlowMode=START,
            WFCondition=IS_EMPTY,
            WFInput={"Type": "Variable", "Variable": _value(found)},
        ),
        _action("exit"),
        _action("conditional", GroupingIdentifier=no_file, WFControlFlowMode=END),
        _action("detect.dictionary", UUID=content, WFInput=_value(found)),
        _get(servers, _result_of(content, "Dictionary"), "servers"),
        _action(
            "repeat.each",
            GroupingIdentifier=each_server,
            WFControlFlowMode=START,
            WFInput=_value(_result_of(servers, "Dictionary Value")),
        ),
        _get(address, server, "address"),
        _get(secret, server, "secret"),
        _post(
            _result_of(address, "Dictionary Value"),
            {"secret": _result_of(secret, "Dictionary Value"), "from": "iPhone"},
        ),
        _action(
            "repeat.each",
            GroupingIdentifier=each_server,
            UUID=_new_id(),
            WFControlFlowMode=END,
        ),
    ]


def build() -> bytes:
    shortcut = {
        "WFWorkflowName": NAME,
        "WFWorkflowClientVersion": "2700.0.4",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {
            "WFWorkflowIconGlyphNumber": 59511,
            "WFWorkflowIconStartColor": 463140863,
        },
        "WFWorkflowImportQuestions": [],
        "WFWorkflowTypes": [],
        "WFWorkflowInputContentItemClasses": ["WFStringContentItem"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowActions": actions(),
    }
    return plistlib.dumps(shortcut, fmt=plistlib.FMT_BINARY)


def _shortcuts(arguments: Sequence[str]) -> str:
    done = subprocess.run(
        [SHORTCUTS, *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=SIGN_SECONDS,
    )
    if done.returncode:
        raise ShortcutError(f"Shortcuts did not work: {done.stderr.strip()}")
    return done.stdout


def is_installed() -> bool:
    """On this Mac. iCloud then brings it to the iPhone."""
    return NAME in _shortcuts(["list"]).splitlines()


def offer() -> None:
    """Open it in the Shortcuts app, where you add it. It takes its name from the file."""
    folder = Path(tempfile.mkdtemp(prefix="sleipnr-"))
    draft, signed = folder / "draft.shortcut", folder / f"{NAME}.shortcut"
    draft.write_bytes(build())
    where = ("--input", str(draft), "--output", str(signed))
    with working("Apple is signing the shortcut"):
        _shortcuts(["sign", "--mode", "anyone", *where])
    subprocess.run(["open", str(signed)], check=True)
