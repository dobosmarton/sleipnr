"""What ./sleipnr files asks first: of what do you want to change the shared files?"""

from collections.abc import Iterable
from typing import Final

from lib.common import ConfigError
from lib.project_sync import store_of
from lib.server_config import Server, Source
from lib.sources import folder_name

from steps.choose_files import choose_shared_files
from steps.choose_folders import choose_folders
from steps.context import Context

DONE: Final = "done"


def choose_again(context: Context) -> None:
    """For code that is there already. Each repository shares files of its own."""
    server = context.server()
    if not server.code:
        raise ConfigError(f"{server.name} has no code yet. Run ./sleipnr add.")
    default = "1"
    while (answer := _pick(context, default)) != DONE:
        _change(context, int(answer) - 1)
        default = DONE


def _pick(context: Context, default: str) -> str:
    rows = _rows(context.server())
    numbers = [str(number) for number in range(1, len(rows) + 1)]
    table = [f"  {number}  {row}" for number, row in zip(numbers, rows, strict=True)]
    context.screen.say("\n".join(["This is what you share now:", *table]))
    question = "Which one do you want to change?"
    return context.screen.choose(question, [*numbers, DONE], default)


def _rows(server: Server) -> list[str]:
    files = [
        f"files of {folder_name(source)} in {project}: {_listed(source.shared.names)}"
        for project, source in server.code
    ]
    folders = [
        f"folders next to the code of {project}: "
        + _listed(folder_name(one) for one in server.sharing(project) if one.is_whole)
        for project in server.projects
    ]
    return [*files, *folders]


def _listed(names: Iterable[str]) -> str:
    return ", ".join(names) or "nothing"


def _change(context: Context, row: int) -> None:
    server = context.server()
    code = server.code
    if row < len(code):
        project, old = code[row]
        new = _choose_files(context, project, old)
        sources = [new if one == old else one for one in server.sources[project]]
    else:
        project = server.projects[row - len(code)]
        before = server.sources.get(project, [])
        sources = choose_folders(context.screen, project, before)
    changed = {"sources": {**server.sources, project: sources}}
    context.files.save_server(server.model_copy(update=changed))


def _choose_files(context: Context, project: str, old: Source) -> Source:
    account = context.server().account_of(project)
    new = choose_shared_files(context.screen, old, account)
    # You saw which keys are sent, so a full one is no accident now.
    store_of(context.files, project, new).allow_full_keys()
    return new
