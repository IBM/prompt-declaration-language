import fnmatch
import json
import sys
from pathlib import Path
from typing import Any, Generator, Generic, Sequence, TypeVar

from .pdl_ast import (
    BlockType,
    ContributeElement,
    ContributeTarget,
    ContributeValue,
    ExpressionType,
    FunctionBlock,
    LocalizedExpression,
    PDLException,
    PDLScopeError,
    get_sampling_defaults,
)
from .pdl_diagnostics import _wrap
from .pdl_dumper import as_json, block_to_dict
from .pdl_lazy import PdlLazy

RefT = TypeVar("RefT")


class Ref(Generic[RefT]):
    def __init__(self, ref: RefT):
        self.ref = ref


GeneratorWrapperYieldT = TypeVar("GeneratorWrapperYieldT")
GeneratorWrapperSendT = TypeVar("GeneratorWrapperSendT")
GeneratorWrapperReturnT = TypeVar("GeneratorWrapperReturnT")


class GeneratorWrapper(
    Generic[GeneratorWrapperYieldT, GeneratorWrapperSendT, GeneratorWrapperReturnT]
):
    value: GeneratorWrapperReturnT

    def __init__(
        self,
        gen: Generator[
            GeneratorWrapperYieldT, GeneratorWrapperSendT, GeneratorWrapperReturnT
        ],
    ):
        self.gen = gen

    def __iter__(self):
        self.value = yield from self.gen


GeneratorReturnT = TypeVar("GeneratorReturnT")


def step_to_completion(gen: Generator[Any, Any, GeneratorReturnT]) -> GeneratorReturnT:
    w = GeneratorWrapper(gen)
    for _ in w:
        pass
    return w.value


ToAsyncT = TypeVar("ToAsyncT")


async def to_async(value: ToAsyncT) -> ToAsyncT:
    return value


def stringify(result):
    if isinstance(result, PdlLazy):
        result = result.result()
    if isinstance(result, str):
        s = result
    elif isinstance(result, FunctionBlock):
        s = ""
    else:
        try:
            s = json.dumps(result)
        except TypeError:
            s = str(result)
    return s


ValueOfExprT = TypeVar("ValueOfExprT")


def value_of_expr(expr: ExpressionType[ValueOfExprT]) -> ValueOfExprT:
    if isinstance(expr, LocalizedExpression):
        if "pdl__result" in expr.model_fields_set:
            v = expr.pdl__result
        else:
            v = expr.pdl__expr
    else:
        v = expr
    return v  # type: ignore


def get_contribute_value(
    contribute: Sequence[ContributeElement] | None,
    target: ContributeTarget,
) -> ContributeValue | None:
    if contribute is None:
        return None
    for item in contribute:
        if isinstance(item, dict):
            value = item.get(target)
            if isinstance(value, ContributeValue):
                return value
    return None


def has_contribute_target(
    contribute: Sequence[ContributeElement] | None,
    target: ContributeTarget,
) -> bool:
    if contribute is None:
        return False
    return target in contribute or get_contribute_value(contribute, target) is not None


def message_post_processing(message: dict) -> dict[str, Any]:
    if ("content" not in message) or (
        "content" in message and message["content"] is None
    ):
        message["content"] = ""
    return message
    # ret = {}
    # for key, value in message.items():
    #     if key == "content" and value is not None:
    #         ret[key] = value
    #     if value is not None:
    #         if isinstance(value, dict):
    #             ret[key] = message_post_processing(value)
    #         else:
    #             ret[key] = value
    # if "content" not in ret:
    #     ret["content"] = ""
    # return ret


def apply_defaults(
    model_id: str,
    params: dict[str, Any],
    all_model_defaults: list[dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    # Never apply defaults to granite-20b-code-instruct-r1.1
    if "granite-20b-code-instruct-r1.1" in model_id:
        return params

    parameters = apply_raw_defaults(model_id, params, all_model_defaults)

    if "decoding_method" in parameters and parameters["decoding_method"] == "sample":
        parameters = apply_raw_defaults(model_id, parameters, get_sampling_defaults())

    return parameters


def apply_raw_defaults(
    model_id: str,
    params: dict[str, Any],
    model_defaults: list[dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Apply defaults to params based on a list of model defaults

    Args:
        model_id: A PDL model ID
        params: The explicit parameters set by in PDL
        model_defaults: A list of dicts, where the keys are globs for model id, and the value is a dict of defaults

    Returns:
        The parameters to send to the LLM
    """

    assert isinstance(model_id, str), f"model_id is a {type(model_id)}"
    assert params is None or isinstance(params, dict), f"params is a {type(params)}"
    assert isinstance(
        model_defaults, list
    ), f"model_defaults is a {type(model_defaults)}"

    # Construct defaults for this model.  If more than one set of default
    # applies, the last seen default "wins".
    default_union = {}
    for model_default in model_defaults:
        assert isinstance(model_default, dict)
        for model_glob, glob_defaults in model_default.items():
            if not isinstance(glob_defaults, dict):
                raise ValueError(
                    f"invalid default type {type(glob_defaults)} for model matcher {model_glob}"
                )
            assert isinstance(glob_defaults, dict)
            if fnmatch.fnmatchcase(model_id, model_glob):
                # print(f"model {model_id} matches {model_glob}, applying {glob_defaults}")
                for k, v in glob_defaults.items():
                    default_union[k] = v

    # Apply final list of defaults to explicit parameters
    retval = {} if params is None else dict(params)
    for k, v in default_union.items():
        if k not in retval or retval[k] is None:
            retval[k] = v
    return retval


def validate_scope(scope: dict):
    """Throw an exception if any key in scope is invalid"""
    validate_pdl_model_defaults(scope["pdl_model_default_parameters"])


def validate_pdl_model_defaults(model_defaults: list[dict[str, dict[str, Any]]]):
    """Throw an exception if the model_defaults is not in expected format

    The two `assert`s this used to carry were stripped under `-O` and, when they
    did fire, produced a bare `AssertionError`. They are real checks now, and all
    three shapes raise the same located error so the caller can say which input
    supplied the value.
    """
    key = "pdl_model_default_parameters"
    if not isinstance(model_defaults, list):
        raise PDLScopeError(
            f"malformed `{key}`: it is not a list of entries",
            path=[key],
            value=model_defaults,
            reason="not-a-list",
        )
    for index, model_default in enumerate(model_defaults):
        path = [key, f"[{index}]"]
        if not isinstance(model_default, dict):
            raise PDLScopeError(
                f"malformed `{key}`: entry {index} is not a mapping of "
                "model-name pattern to parameters",
                path=path,
                value=model_default,
                reason="entry-not-a-mapping",
            )
        for model_glob, glob_defaults in model_default.items():
            if not isinstance(glob_defaults, dict):
                raise PDLScopeError(
                    f"malformed `{key}`: the pattern {model_glob} is mapped to "
                    f"{glob_defaults}, which is not a table of parameters",
                    path=path,
                    pattern=model_glob,
                    value=glob_defaults,
                    reason="value-not-a-table",
                )


def redact_secrets(data: Any, secrets: list[str]) -> Any:
    """Recursively redact secrets from a data structure.

    Args:
        data: The data structure to redact (can be dict, list, str, or primitive).
        secrets: List of secret strings to redact.

    Returns:
        A copy of the data structure with secrets replaced by '[REDACTED]'.
    """
    if not secrets:
        return data

    if isinstance(data, str):
        s = data
        for secret in secrets:
            s = s.replace(secret, "[REDACTED]")
        return s

    if isinstance(data, dict):
        return {k: redact_secrets(v, secrets) for k, v in data.items()}

    if isinstance(data, list):
        return [redact_secrets(item, secrets) for item in data]

    # Primitives (int, float, bool, None) pass through unchanged
    return data


def write_trace(
    trace_file: str | Path,
    trace: BlockType,
    secrets: list[str] | None = None,
):
    """Write the execution trace into a file.

    Args:
        trace_file:  File to save the execution trace.
        trace: Execution trace.
        secrets: Optional list of secret strings to redact from the trace.
                 Any string value containing a secret will be replaced with '[REDACTED]'.
    """
    try:
        d: Any = block_to_dict(trace, json_compatible=True)
        d = as_json(d)

        # Redact secrets if provided
        if secrets:
            d = redact_secrets(d, secrets)

        with open(trace_file, "w", encoding="utf-8") as fp:
            json.dump(d, fp)
    except OSError as e:
        reason = e.strerror.lower() if e.strerror else str(e)
        print(
            f"could not write the trace to `{trace_file}`: {reason}\n\n"
            "  The program ran; only the `--trace` file was not written.",
            file=sys.stderr,
        )
    except Exception as e:  # pylint: disable=broad-except
        print(
            f"could not write the trace to `{trace_file}`: " f"{type(e).__name__}: {e}",
            file=sys.stderr,
        )


def exception_text(exc: BaseException) -> str:
    """`ZeroDivisionError: division by zero` -- the type and its message.

    Never the repr. `ValueError('command exited with non zero code: 7')`,
    `AssertionError()` and `FileNotFoundError(2, 'No such file or directory')`
    all reached users as headers; each is Python quoting itself, and the second
    says nothing at all. A PDL exception carries a rendered message and is
    quoted as that.
    """
    if isinstance(exc, PDLException):
        text = getattr(exc, "text", None) or getattr(exc, "message", None)
        if isinstance(text, str) and text:
            return text
    if isinstance(exc, FileNotFoundError) and exc.filename:
        return f"no such file: `{exc.filename}`"
    # The first line only: a provider SDK's message can carry a whole
    # traceback in `str(exc)`, and none of it is the user's to act on.
    detail = str(exc).strip().split("\n", 1)[0].strip()
    name = type(exc).__name__
    if not detail:
        return name
    if name in detail[: len(name) + 40]:
        # `litellm.BadRequestError: ...` already names itself.
        return detail
    return f"{name}: {detail}"


def model_call_message(model_id: str, detail: str) -> str:
    """The provider's text, in the header when short and wrapped below it when not.

    LiteLLM's messages run to several lines; put in the header they were
    clipped at the header bound and the part naming the model was lost.
    """
    head = f"Error during '{model_id}' model call"
    if len(detail) <= 100 and "\n" not in detail:
        return f"{head}: {detail}"
    return head + "\n\n" + "\n".join(_wrap(detail))


class Resample(Exception):
    def __init__(self, state, score):
        self.state = state
        self.score = score
