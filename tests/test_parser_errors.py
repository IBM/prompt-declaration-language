"""Diagnostics for a block's `parser:`, and the values it must keep returning.

A parser error is located at the `parser:` key -- or deeper, at the `regex:` or
the `spec:` key at fault -- and quotes the block's output in `output:N` rows,
which are never mistaken for lines of the program. Only failures change: every
value a parser returned before, it still returns.
"""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_location_utils import located_message


def run_error(prog: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog)
    assert exc.value.loc is not None
    return located_message(exc.value.loc, exc.value.message)


@pytest.mark.parametrize(
    "prog, expected",
    [
        # `csv.reader(StringIO(None))` reads an empty text.
        ("data: null\nparser: csv\n", []),
        # `json_repair` repairs a list into an empty string.
        ("data: [1]\nparser: json\n", ""),
        # A pattern that does not match gives `null`.
        ("text: abc\nparser:\n  regex: 'x+'\n", None),
        ("text: a1b2\nparser:\n  regex: '[0-9]'\n  mode: findall\n", ["1", "2"]),
        ("text: 'a: 1'\nparser: yaml\n", {"a": 1}),
    ],
)
def test_values_parsers_return_are_unchanged(prog, expected):
    assert exec_str(prog) == expected


@pytest.mark.parametrize("parser", ["json", "jsonl", "yaml", "csv"])
def test_a_value_that_is_not_text_is_named(parser):
    assert run_error(f"data: 3\nparser: {parser}\n") == (
        f"<program>:2:1 - `parser: {parser}` needs text,"
        " but the block's result is an integer: `3`"
        "\n  in parser"
        "\n"
        "\n  help: remove the `parser:`; the result is already an integer."
    )


def test_jsonl_names_the_line_of_the_output_that_failed():
    prog = 'text: |\n  {"a": 1}\n  oops\nparser: jsonl\n'
    assert run_error(prog) == (
        "<program>:4:1 - `parser: jsonl` could not parse line 2 of the block's output"
        "\n  in parser"
        "\n"
        "\noutput:2 | oops"
        "\n         | ^ Expecting value"
    )


def test_jsonl_on_one_pretty_printed_document_suggests_json():
    prog = 'text: |\n  {\n    "a": 1\n  }\nparser: jsonl\n'
    assert run_error(prog).endswith(
        "help: the whole output is one JSON value; use `parser: json`."
    )


def test_control_characters_in_the_output_are_not_printed():
    message = run_error('text: "\\e[31mred\\n"\nparser: jsonl\n')
    assert "\x1b" not in message
    assert "output:1 |  [31mred" in message


def test_yaml_points_into_the_output():
    assert run_error("text: '[1, 2'\nparser: yaml\n") == (
        "<program>:2:1 - `parser: yaml` could not parse the block's output"
        "\n  in parser"
        "\n"
        "\noutput:1 | [1, 2"
        "\n         |      ^ expected ',' or ']', but got '<stream end>'"
    )


@pytest.mark.parametrize("mode", ["search", "match", "fullmatch", "split", "findall"])
def test_a_bad_pattern_is_reported_in_every_mode(mode):
    """`split` and `findall` used to reach the user as a traceback."""
    message = run_error(f"text: abc\nparser:\n  regex: '('\n  mode: {mode}\n")
    assert message.startswith(
        "<program>:3:3 - `regex:` is not a valid regular expression"
        "\n  in parser.regex"
    )


@pytest.mark.parametrize(
    "regex, key, help_text",
    [
        ("(?P<first>a)b", "second", "rename the key to `first`"),
        ("(?P<first>a)(?P<second>b)", "secnd", "did you mean `second`?"),
        ("(?P<one>a)(?P<two>b)", "three", "the pattern's groups are `one` and `two`."),
        ("ab", "x", "name a group in the pattern, e.g. `(?P<x>...)`"),
    ],
)
def test_a_spec_key_with_no_group_is_located_at_the_key(regex, key, help_text):
    prog = f"text: ab\nparser:\n  regex: '{regex}'\n  spec:\n    {key}: string\n"
    message = run_error(prog)
    assert message.startswith(
        f"<program>:5:5 - the `regex:` pattern has no group named `{key}`"
        f"\n  in parser.spec.{key}"
    )
    assert help_text in message


def test_a_pdl_parser_is_reported_as_not_implemented():
    prog = "text: 'name: Ada'\nparser:\n  pdl:\n    object:\n      name: string\n"
    assert run_error(prog).startswith(
        "<program>:2:1 - `parser:` with a `pdl:` sub-program is not implemented"
        "\n  in parser"
    )
