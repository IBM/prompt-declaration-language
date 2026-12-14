"""Runtime diagnostics: type errors under one header, model failures reported
once, and `contribute:` entries that name nothing PDL can contribute to."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PdlLocationType, PDLRuntimeError
from pdl.pdl_diagnostics import exception_text, model_call_message
from pdl.pdl_location_utils import located_message, split_located


def run_error(prog: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog)
    assert exc.value.loc is not None
    return located_message(exc.value.loc, exc.value.message)


# --- Type errors ---------------------------------------------------------------


def test_one_type_error_is_raised_under_its_own_header():
    assert run_error("text: hello\nspec: integer\n") == (
        "<program>:2:1 - the block's result should be an integer,"
        " but `hello` is a string"
        "\n  in spec"
    )


def test_several_type_errors_keep_the_header_that_groups_them():
    message = run_error("data: {a: x, b: y}\nspec: {a: integer, b: integer}\n")
    assert message.startswith(
        "<program>:2:1 - Type errors during spec checking:\n  in spec\n"
    )
    assert "`a:` should be an integer" in message
    assert "`b:` should be an integer" in message


def test_a_function_result_names_the_function():
    prog = (
        "defs:\n"
        "  f:\n"
        "    function: {}\n"
        "    spec: integer\n"
        "    return: hi\n"
        "call: ${ f }\n"
    )
    assert run_error(prog) == (
        "<program>:5:5 - the result of `f` should be an integer,"
        " but `hi` is a string"
        "\n  in defs.f.return"
    )


@pytest.mark.parametrize(
    "text, file, expected",
    [
        ("a.pdl:3:5 - boom\n  in x", "a.pdl", (3, 5, "boom\n  in x")),
        ("a.pdl:3 - boom", "a.pdl", (3, 0, "boom")),
        ("line 4 - boom", "", (4, 0, "boom")),
        ("dir:a.pdl:3:5 - boom", "dir:a.pdl", (3, 5, "boom")),
    ],
)
def test_split_located_undoes_the_header(text, file, expected):
    split = split_located(text, file)
    assert split is not None
    loc, message = split
    assert (loc.line, loc.col, message) == expected
    assert loc == PdlLocationType(path=[], file=file, line=loc.line, col=loc.col)


@pytest.mark.parametrize("text", ["b.pdl:3:5 - boom", "a.pdl - boom", "boom"])
def test_split_located_leaves_other_text_alone(text):
    assert split_located(text, "a.pdl") is None


# --- Model calls ---------------------------------------------------------------


def test_exception_text_is_not_a_repr():
    assert exception_text(ConnectionError("refused")) == "ConnectionError: refused"
    assert exception_text(AssertionError()) == "AssertionError"
    assert exception_text(ValueError("first\nsecond")) == "ValueError: first"


def test_exception_text_does_not_name_a_type_twice():
    class BadRequestError(Exception):
        pass

    exc = BadRequestError("litellm.BadRequestError: no provider")
    assert exception_text(exc) == "litellm.BadRequestError: no provider"


def test_a_long_model_error_moves_off_the_header():
    assert model_call_message("m", "short") == "Error during 'm' model call: short"
    long = model_call_message("m", "word " * 40)
    assert long.startswith("Error during 'm' model call\n\n  word word")


# --- contribute: ---------------------------------------------------------------


def test_a_contribute_entry_with_two_keys():
    prog = (
        "text: x\n"
        "contribute:\n"
        "  - stdout: {value: a}\n"
        "    stderr: {value: b}\n"
    )
    assert run_error(prog) == (
        "<program>:3:5 - a `contribute:` entry should have one key,"
        " but this one has 2: `stdout` and `stderr`"
        "\n  in contribute[0]"
        "\n"
        "\n  help: give each key its own item in the list."
    )


def test_an_unknown_contribute_target_gets_a_near_miss():
    assert run_error("text: hi\ncontribute: [stdoutt]\n").endswith(
        "help: did you mean `stdout`?"
    )


def test_an_unknown_contribute_target_with_no_near_miss_lists_the_targets():
    assert run_error("text: hi\ncontribute: [zzz]\n").endswith(
        "help: use `result`, `context`, `stdout` or `stderr`, or the name of an"
        "\n        aggregator."
    )


def test_a_contribute_target_that_is_not_an_aggregator():
    assert run_error("defs:\n  x: 3\ntext: hi\ncontribute: [x]\n") == (
        "<program>:4:14 - `contribute:` names `x`, which is an integer,"
        " not an aggregator"
        "\n  in contribute[0]"
    )


def test_a_contribute_expression_keeps_its_evaluation_error():
    assert "Error during the evaluation of ${ a.b }" in run_error(
        "text: hi\ncontribute: [a.b]\n"
    )
