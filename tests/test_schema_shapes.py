"""What the schema error analyzer says when a field has the wrong shape or type.

Each message names the field, the shape it wants and the shape it got. A help
line rewrites the value only when the rewrite passes the schema, so none of the
suggestions here can be followed into a second error.
"""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_parser import PDLParseError, parse_str
from pdl.pdl_schema_error_analyzer import is_of_type


def parse_errors(prog: str) -> str:
    with pytest.raises(PDLParseError) as exc:
        parse_str(prog)
    return "\n".join(exc.value.message)


def test_a_wrong_scalar_names_the_field_and_both_types():
    assert parse_errors("text: hi\nrole: 42\n") == (
        "<program>:2:1 - `role:` should be a string, but `42` is an integer"
        "\n  in role"
    )


def test_a_union_lists_the_keys_its_mapping_takes():
    message = parse_errors("text: hi\nretry: three\n")
    assert message.startswith(
        "<program>:2:1 - `retry:` should be an integer or a mapping,"
        " but `three` is a string\n  in retry"
    )
    assert "As a mapping, `retry:` takes the keys `tries`" in message


@pytest.mark.parametrize("parser", ["JSON", "Yaml", "jsonl"])
def test_a_lowercased_field_accepts_any_case(parser):
    """pydantic lowercases `parser:`, so the analyzer must not report `JSON`."""
    parse_str(f"text: '{{}}'\nparser: {parser}\n")


def test_a_field_that_is_not_lowercased_reports_its_case():
    assert parse_errors("model: ollama/x\nplatform: LITELLM\n") == (
        "<program>:2:1 - `LITELLM` is not a valid value for `platform:`"
        "\n  in platform"
        "\n"
        "\n  `platform:` accepts `litellm`."
    )


@pytest.mark.parametrize("jitter", ["[1, 2]", "[0.5, 2]"])
def test_an_integer_is_a_number(jitter):
    parse_str(f"text: hi\nretry:\n  tries: 2\n  jitter: {jitter}\n")


def test_is_of_type_reads_types_as_pydantic_does():
    assert is_of_type(float, 1)
    assert is_of_type(float, 1.5)
    assert not is_of_type(float, True)
    assert not is_of_type(str, 1)
    assert is_of_type(None, None)


def test_a_bare_value_is_wrapped_in_a_list():
    assert parse_errors("text: hi\ncontribute: result\n") == (
        "<program>:2:1 - `contribute:` should be a list,"
        " but `result` is a string"
        "\n  in contribute"
        "\n"
        "\n  help: put the value in a list: contribute: [result]"
    )


def test_no_wrap_is_offered_when_the_list_would_still_be_wrong():
    """`[5]` is not a valid `contribute:` either, so no help is given."""
    assert parse_errors("text: hi\ncontribute: 5\n") == (
        "<program>:2:1 - `contribute:` should be a list, but `5` is an integer"
        "\n  in contribute"
    )


def test_a_list_of_one_key_mappings_is_merged():
    assert parse_errors("defs:\n- greeting: hi\ntext: hi\n").endswith(
        "help: write the entries as one mapping: defs: {greeting: hi}"
    )


def test_no_merge_is_offered_when_keys_repeat():
    """Merging would drop the first `a:`, so the list is not rewritten."""
    assert parse_errors("defs:\n- a: 1\n- a: 2\ntext: hi\n") == (
        "<program>:1:1 - `defs:` should be a mapping,"
        " but `[{a: 1}, {a: 2}]` is a list"
        "\n  in defs"
    )


def test_one_block_in_a_list_is_unwrapped():
    assert parse_errors("text: hi\nfallback:\n- text: recovering\n").endswith(
        "help: write the one block on its own: fallback: {text: recovering}"
    )


def test_several_blocks_in_a_list_become_a_sequence():
    assert parse_errors("text: hi\nfallback:\n- text: a\n- text: b\n").endswith(
        "help: run them in order from one block:"
        "\n        fallback: {text: [{text: a}, {text: b}]}"
    )


def test_a_list_of_the_wrong_length_keeps_its_first_items():
    """`jitter:` is a pair; checking it used to crash the analyzer."""
    assert parse_errors("text: hi\nretry:\n  jitter: [1, 2, 3]\n") == (
        "<program>:3:3 - the list in `jitter:` should have exactly 2 items,"
        " but it has 3"
        "\n  in retry.jitter"
        "\n"
        "\n  help: keep the first 2 items: jitter: [1, 2]"
    )


def test_the_validator_is_quoted_when_the_schema_says_nothing():
    """`exceptions:` holds exception classes, which JSON Schema cannot express."""
    assert parse_errors("text: a\nretry:\n  exceptions: 5\n").startswith(
        "<program>:3:3 - `exceptions:` has a value PDL does not accept: `5`"
        "\n  in retry.exceptions"
        "\n"
        "\n  note: the validator said: "
    )


def test_a_spec_failure_names_the_blocks_result():
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str("text: hello\nspec: integer\n")
    assert (
        "the block's result should be an integer, but `hello` is a string"
        in exc.value.message
    )


def test_missing_arguments_are_named():
    prog = (
        "defs:\n"
        "  f:\n"
        "    function:\n"
        "      name: string\n"
        "    return: ${name}\n"
        "text:\n"
        "- call: ${f}\n"
        "  args: {}\n"
    )
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog)
    assert "the arguments lack the required `name`" in exc.value.message
