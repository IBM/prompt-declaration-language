import re
from asyncio import AbstractEventLoop, new_event_loop, set_event_loop
from threading import Thread
from typing import Any

from termcolor import colored

from .pdl_ast import BlockKind
from .pdl_utils import stringify


def _start_background_loop(loop):
    set_event_loop(loop)
    try:
        loop.run_forever()
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


def create_event_loop_thread() -> AbstractEventLoop:
    loop = new_event_loop()
    loop_thread = Thread(target=_start_background_loop, args=(loop,), daemon=True)
    loop_thread.start()
    return loop


def color_of(kind: BlockKind):
    color: str | None
    match kind:
        case BlockKind.FUNCTION:
            color = None
        case BlockKind.CALL:
            color = None
        case BlockKind.MODEL:
            color = "green"
        case BlockKind.CODE:
            color = "magenta"
        case BlockKind.GET:
            color = None
        case BlockKind.DATA:
            color = None
        case BlockKind.SEQUENCE:
            color = None
        case BlockKind.TEXT:
            color = None
        case BlockKind.LASTOF:
            color = None
        case BlockKind.ARRAY:
            color = None
        case BlockKind.OBJECT:
            color = None
        case BlockKind.MESSAGE:
            color = None
        case BlockKind.IF:
            color = None
        case BlockKind.MATCH:
            color = None
        case BlockKind.REPEAT:
            color = None
        case BlockKind.MAP:
            color = None
        case BlockKind.READ:
            color = None
        case BlockKind.INCLUDE:
            color = None
        case BlockKind.IMPORT:
            color = None
        case BlockKind.FACTOR:
            color = None
        case BlockKind.AGGREGATOR:
            color = None
        case BlockKind.EMPTY:
            color = None
        case BlockKind.ERROR:
            color = "red"
    return color


def color_of_role(role: str):
    color: str | None = None
    match role:
        case "assistant":
            color = "green"
        case "user":
            color = None
        case "system":
            color = "cyan"
        case "available_tools":
            color = "magenta"
    return color


_AT_LINE_START = True
"""Whether the text streamed to stdout so far ends with a newline."""

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def note_written(text: str) -> None:
    """Record `text` as the last text written to stdout."""
    global _AT_LINE_START  # pylint: disable=global-statement
    text = _ANSI_ESCAPE.sub("", text)
    if text:
        _AT_LINE_START = text.endswith("\n")


def ensure_line_start() -> None:
    """End a partial line of streamed output before a diagnostic is printed.

    Streamed output is written without a final newline, so a diagnostic
    printed on stderr after it would start in the middle of the program's last
    line: `partial outputprog.pdl:3:5 - ...`. The newline goes to stdout, as
    `generate` writes one there after streamed output that succeeds.
    """
    global _AT_LINE_START  # pylint: disable=global-statement
    if not _AT_LINE_START:
        print(flush=True)
        _AT_LINE_START = True


def yield_result(result: Any, kind: BlockKind) -> None:
    if color_of(kind) is None:
        text = stringify(result)
    else:
        text = colored(stringify(result), color_of(kind))
    print(text, end="", flush=True)
    note_written(text)


_LAST_ROLE = None
ROLE_COLOR = "blue"


def yield_background(background) -> None:
    global _LAST_ROLE  # pylint: disable= global-statement
    if len(background) > 0 and background[0]["role"] == _LAST_ROLE:
        s = background[0]["content"]
        _LAST_ROLE = background[-1]["role"]
        background = background[1:]
    else:
        s = "\n"
    s += "\n".join(
        [
            f"{colored(msg['role'], ROLE_COLOR)}: {colored(msg['content'], color_of_role(msg['role']))}"
            for msg in background
        ]
    )
    print(s, end="", flush=True)
    note_written(s)
