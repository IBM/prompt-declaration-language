"""The initial scope of the `pdl` and `pdl-infer` command lines.

Both tools build it the same way: PDL's built-in model defaults, then the
variables of a `-f` data file, then those of a `-d` argument, each overriding
the one before, and the result checked by `validate_scope`. Every failure on
the way is raised as a `PDLException` whose `.text` is ready to print, and none
of them is about the program, which has not been read yet.
"""

import json
from pathlib import Path
from typing import Any

import yaml

from .pdl_ast import PDLScopeError, get_default_model_parameters
from .pdl_diagnostics import (
    ORIGIN_ARGUMENT,
    ORIGIN_DATA_FILE,
    model_defaults_diagnostic,
    wrap,
)
from .pdl_parser import PDLParseError, source_read_error, yaml_error
from .pdl_utils import validate_scope

MODEL_DEFAULTS_KEY = "pdl_model_default_parameters"


def load_initial_scope(
    data_file: str | None,
    data: str | None,
    program: str | None = None,
) -> dict[str, Any]:
    """Build and validate the initial scope out of the built-in defaults, `-f` and `-d`.

    `program` is the path of the program being run. It is only named in the
    messages, so that a reader is told which of their inputs is broken.

    A malformed `pdl_model_default_parameters` is reported against the input
    that supplied it. That origin is not guessed: the three sources are merged
    in a known order, so a membership test on each dict as it is merged names
    the last one to supply the key exactly.
    """
    scope: dict[str, Any] = {MODEL_DEFAULTS_KEY: get_default_model_parameters()}
    origin, origin_file = "builtin", ""

    if data_file is not None:
        path = Path(data_file)
        try:
            with open(path, "r", encoding="utf-8") as scope_fp:
                raw = scope_fp.read()
        except (FileNotFoundError, IsADirectoryError, PermissionError) as exc:
            raise source_read_error(path, exc, data_file=True) from exc
        try:
            # Loaded from a string rather than the stream so that a syntax error
            # gets the whole file as its excerpt: PyYAML truncates `mark.buffer`
            # on the stream path.
            loaded = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise yaml_error(
                exc,
                raw,
                str(path),
                origin=ORIGIN_DATA_FILE,
                program=program,
                code="E-CLI-003",
            ) from exc
        loaded = _require_mapping(
            loaded, f"`-f {data_file}`", "the file", "`name: value`"
        )
        if MODEL_DEFAULTS_KEY in loaded:
            origin, origin_file = ORIGIN_DATA_FILE, str(path)
        scope = scope | loaded

    if data is not None:
        try:
            loaded = yaml.safe_load(data)
        except yaml.YAMLError as exc:
            raise yaml_error(
                exc,
                data,
                "--data",
                origin=ORIGIN_ARGUMENT,
                program=program,
                code="E-CLI-003",
            ) from exc
        loaded = _require_mapping(
            loaded, "`--data` (`-d`)", "the argument", "-d '{name: value}'"
        )
        if MODEL_DEFAULTS_KEY in loaded:
            origin, origin_file = ORIGIN_ARGUMENT, "--data"
        scope = scope | loaded

    try:
        validate_scope(scope)
    except PDLScopeError as exc:
        if exc.path[:1] != [MODEL_DEFAULTS_KEY]:
            raise
        rendered = model_defaults_diagnostic(
            path=exc.path,
            pattern=exc.pattern,
            value=exc.value,
            reason=exc.reason,
            origin=origin,
            origin_file=origin_file,
            program=program,
        ).text
        raise PDLScopeError(
            rendered,
            path=exc.path,
            pattern=exc.pattern,
            value=exc.value,
            reason=exc.reason,
        ) from exc
    return scope


_SHAPES: dict[type, str] = {
    type(None): "empty",
    bool: "a boolean",
    int: "an integer",
    float: "a number",
    str: "a string",
    list: "a list",
}


def _require_mapping(loaded: Any, option: str, what: str, example: str) -> dict:
    """The parsed `-d`/`-f` value as a mapping, or an error about its shape.

    `-d foo` and a data file holding a YAML list both parsed, then crashed on
    `scope | loaded` with a `TypeError` traceback. Nothing that is not a
    mapping can name variables, so the shape is checked here. An empty value
    crashed the same way and is reported the same way: accepting it as "no
    variables" would turn a failing command into a succeeding one.
    """
    if isinstance(loaded, dict):
        return loaded
    shape = _SHAPES.get(type(loaded), type(loaded).__name__)
    if loaded is None:
        evidence = "It holds no YAML value at all."
    else:
        shown = json.dumps(loaded, default=str)
        if len(shown) > 40:
            shown = shown[:40] + "..."
        evidence = f"It parsed as `{shown}`."
    raise PDLParseError(
        [
            f"{option} must be a YAML mapping of variable names to values, but "
            f"{what} is {shape}\n\n"
            + "\n".join(
                wrap(
                    f"{evidence} Each top-level key becomes a variable the program "
                    "can read, so anything other than a mapping has nothing to "
                    "bind it to."
                )
            )
            + f"\n\n  help: write it as a mapping, e.g. {example}"
        ]
    )
