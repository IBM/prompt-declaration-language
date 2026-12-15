"""A `${ }` expression that fails, reported in PDL's words rather than Jinja's."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_diagnostics import expression_text, undefined_value_text

D = "  d:\n    data: {a: 1, name: x}\n"


def message_of(program: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str(program)
    return exc_info.value.message


@pytest.mark.parametrize(
    "program, detail",
    [
        ("defs:\n" + D + "text: '${ d.x }'", "the mapping has no key `x`"),
        ("defs:\n" + D + "text: '${ d[\"x\"] }'", "the mapping has no key `x`"),
        ("defs:\n" + D + "text: '${ d[5] }'", "the mapping has no key `5`"),
        ("defs:\n  x: null\ntext: '${ x.y }'", "the value is null, so it has no `y`"),
        (
            "defs:\n  x: null\ntext: '${ x[0] }'",
            "the value is null, so it has no item 0",
        ),
        (
            "defs:\n  l:\n    data: [1, 2]\ntext: '${ l[5] }'",
            "the list has no item at index 5",
        ),
        (
            "defs:\n  s: abc\ntext: '${ s[10] }'",
            "the string has no character at index 10",
        ),
        ("defs:\n  s: abc\ntext: '${ s.foo }'", "a string has no attribute `foo`"),
        ("defs:\n  n: 3\ntext: '${ n.foo }'", "an integer has no attribute `foo`"),
    ],
)
def test_jinja_messages_are_reworded(program, detail):
    assert message_of(program).split(": ", 1)[1] == detail


def test_an_undefined_name_gets_a_near_miss():
    message = message_of("defs:\n  name: Ada\ntext: '${ nmae }'")
    assert message == (
        "Error during the evaluation of ${ nmae }: 'nmae' is undefined\n"
        "\n"
        "  help: did you mean `name`?"
    )


@pytest.mark.parametrize(
    "program",
    [
        "text: '${ zzz }'",
        # PDL's own names are not offered.
        "text: '${ stdlb }'",
        "text: '${ pdl_contxt }'",
    ],
)
def test_no_near_miss_without_a_close_user_name(program):
    assert "help:" not in message_of(program)


def test_other_errors_are_quoted_as_they_are():
    assert message_of("text: '${ 1 + \"a\" }'").endswith(
        "unsupported operand type(s) for +: 'int' and 'str'"
    )


def test_a_multiline_template_is_quoted_on_one_line():
    message = message_of("defs:\n" + D + "text: |\n  line one ${ d.x }\n  line two\n")
    assert message == (
        "Error during the evaluation of line one ${ d.x } line two: "
        "the mapping has no key `x`"
    )


def test_a_multiline_syntax_error_is_quoted_on_one_line():
    assert message_of("text: |\n  a ${ (x }\n  b\n") == (
        "Syntax error in a ${ (x } b: unexpected '}', expected ')'"
    )


@pytest.mark.parametrize(
    "expr, text",
    [
        ("${ x }", "${ x }"),
        # A single line is left exactly as written.
        ("${  x  }", "${  x  }"),
        ("a\n  ${ x }\n", "a ${ x }"),
        ("x\n" * 40, "x " * 29 + "x ..."),
    ],
)
def test_expression_text(expr, text):
    assert expression_text(expr) == text


def test_an_unknown_shape_is_returned_unchanged():
    assert undefined_value_text("something else", ["name"]) == "something else"


@pytest.mark.parametrize(
    "program, result",
    [
        ("defs:\n" + D + "text: '${ d.a }'", "1"),
        ("defs:\n  name: Ada\ntext: '${ name }'", "Ada"),
    ],
)
def test_valid_expressions_are_unchanged(program, result):
    assert exec_str(program) == result
