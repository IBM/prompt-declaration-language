"""A model block's `input:` and `parameters:` of the wrong shape."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_diagnostics import model_input_diagnostic, model_parameters_diagnostic
from pdl.pdl_location_utils import get_loc_string

MODEL = "ollama/granite"
MOCK = "parameters: {mock_response: World}"


def error_of(program: str) -> PDLRuntimeError:
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str(program)
    return exc_info.value


def test_input_that_is_a_number():
    exc = error_of(f"text:\n  - model: {MODEL}\n    input: 42\n")
    assert exc.message == (
        "`input:` of a model block should be text or a list of messages, "
        "but `42` is an integer"
    )
    assert exc.loc is not None
    assert get_loc_string(exc.loc) == "<program>:3:5 - "
    assert exc.loc.path == ["text", "[0]", "input"]


def test_input_list_with_an_item_that_is_not_a_message():
    exc = error_of(
        f"model: {MODEL}\n" "input:\n" "  data: [{role: user, content: hi}, 3]\n"
    )
    assert exc.message.endswith(
        "but an item of the list is not a message: `3` is an integer"
    )


@pytest.mark.parametrize(
    "value, found",
    [
        (None, "it is null"),
        (["hi"], "an item of the list is not a message: `hi` is a string"),
        ([[{"role": "user"}], [1.5]], "an item of the list is not a message: `1.5`"),
        (object(), "it is a Python `object`"),
    ],
)
def test_input_diagnostic_says_what_was_found(value, found):
    assert found in model_input_diagnostic(value).text


@pytest.mark.parametrize(
    "input_",
    [
        "hello",
        "{data: {role: user, content: hello}}",
        "{data: [{role: user, content: hello}]}",
    ],
)
def test_text_and_messages_are_accepted(input_):
    assert exec_str(f"model: {MODEL}\ninput: {input_}\n{MOCK}\n") == "World"


def test_parameters_that_are_a_string():
    exc = error_of(f'model: {MODEL}\ninput: hi\nparameters: "temperature=0"\n')
    assert exc.message == (
        "`parameters:` should be a mapping, but `temperature=0` is a string\n"
        "\n"
        "  help: write it as a mapping: parameters: {temperature: 0}"
    )
    assert exc.loc is not None
    assert get_loc_string(exc.loc) == "<program>:3:1 - "
    assert exc.loc.path == ["parameters"]


def test_parameters_computed_by_an_expression_get_no_rewrite():
    exc = error_of(
        "defs:\n"
        "  p: temperature=0\n"
        f"model: {MODEL}\n"
        "input: hi\n"
        "parameters: ${ p }\n"
    )
    assert exc.message == (
        "`parameters:` should be a mapping, but `temperature=0` is a string"
    )


def test_input_is_reported_before_parameters():
    exc = error_of(f'model: {MODEL}\ninput: 42\nparameters: "temperature=0"\n')
    assert exc.message.startswith("`input:` of a model block")


@pytest.mark.parametrize(
    "value, text",
    [
        (
            "temperature=0, seed=1",
            "  help: write it as a mapping: parameters: {temperature: 0, seed: 1}",
        ),
        ("temperature: 0", None),
        ("t=", None),
        ("0=1", None),
        ([1, 2], None),
    ],
)
def test_parameters_rewrite_only_when_it_parses(value, text):
    diagnostic = model_parameters_diagnostic(value).text
    if text is None:
        assert "help:" not in diagnostic
    else:
        assert diagnostic.endswith(text)


def test_parameters_computed_as_a_mapping_are_accepted():
    program = (
        "defs:\n"
        "  p:\n"
        "    data: {mock_response: World}\n"
        f"model: {MODEL}\n"
        "input: hi\n"
        "parameters: ${ p }\n"
    )
    assert exec_str(program) == "World"
