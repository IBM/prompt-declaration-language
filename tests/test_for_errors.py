"""`for:` diagnostics: a variable bound to something other than a list, and
lists of different lengths."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_diagnostics import for_lengths_diagnostic, for_not_a_list_diagnostic
from pdl.pdl_location_utils import located_message


def run_error(prog: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog)
    assert exc.value.loc is not None
    return located_message(exc.value.loc, exc.value.message)


# --- Not a list ----------------------------------------------------------------


def test_a_string_is_not_looped_over_character_by_character():
    assert run_error("for:\n  i: abc\nrepeat: ${ i }\n") == (
        "<program>:2:3 - `i:` in `for:` should be a list, but `abc` is a string"
        "\n  in for.i"
        "\n\n  help: to loop over its characters, use `${ ... | list }`."
    )


def test_the_help_for_a_string_works():
    assert exec_str('for:\n  i: ${ "abc" | list }\nrepeat: ${ i }\n') == "abc"


def test_a_string_from_an_expression_is_refused():
    prog = "defs:\n  s: abc\nfor:\n  i: ${ s }\nrepeat: ${ i }\n"
    assert run_error(prog).startswith(
        "<program>:4:3 - `i:` in `for:` should be a list, but `abc` is a string"
    )


def test_an_empty_string_is_refused():
    prog = 'for:\n  i: ${ "" }\nrepeat: ${ i }\n'
    assert run_error(prog) == (
        "<program>:2:3 - `i:` in `for:` should be a list,"
        " but it is an empty string\n  in for.i"
    )


def test_binary_data_is_refused():
    prog = (
        "defs:\n"
        "  raw:\n"
        "    lang: python\n"
        "    code: result = b'hi'\n"
        "for:\n"
        "  chunk: ${ raw }\n"
        "repeat: ${ chunk }\n"
    )
    assert run_error(prog) == (
        "<program>:6:3 - `chunk:` in `for:` should be a list,"
        " but it is binary data (2 bytes)\n  in for.chunk"
    )


def test_a_number_is_refused():
    prog = "defs:\n  n: 42\nfor:\n  i: ${ n }\nrepeat: ${ i }\n"
    assert run_error(prog) == (
        "<program>:4:3 - `i:` in `for:` should be a list, but `42` is an integer"
        "\n  in for.i"
    )


@pytest.mark.parametrize(
    "value, found",
    [
        (None, "it is null"),
        (True, "`true` is a boolean"),
        (1.5, "`1.5` is a number"),
        (object(), "it is a Python `object`"),
        (bytearray(b"xyz"), "it is binary data (3 bytes)"),
    ],
)
def test_the_value_is_described_in_pdl_words(value, found):
    text = for_not_a_list_diagnostic(name="i", value=value).text
    assert text == f"`i:` in `for:` should be a list, but {found}"


def test_other_iterables_are_still_looped_over():
    prog = (
        "defs:\n"
        "  d:\n"
        "    data: {a: 1, b: 2}\n"
        "for:\n"
        "  k: ${ d.keys() }\n"
        "repeat: ${ k }\n"
    )
    assert exec_str(prog) == "ab"


def test_a_list_is_looped_over():
    assert exec_str("for:\n  i: [1, 2, 3]\nrepeat: ${ i }\n") == "123"


# --- Lengths -------------------------------------------------------------------


def test_lists_of_different_lengths_say_which_is_which():
    prog = "for:\n  i: [1, 2, 3]\n  j: [1, 2]\nrepeat: ${ i }\n"
    assert run_error(prog) == (
        "<program>:1:1 - the lists in `for:` should have the same length,"
        " but `i` has 3 items and `j` has 2 items\n  in for"
    )


def test_three_lists_are_counted_in_order():
    text = for_lengths_diagnostic(lengths={"a": 1, "b": 0, "c": 2}).text
    assert text == (
        "the lists in `for:` should have the same length,"
        " but `a` has 1 item, `b` has 0 items and `c` has 2 items"
    )


def test_an_empty_for_names_no_list():
    assert run_error("for: {}\nrepeat: x\n") == (
        "<program>:1:1 - `for:` should name at least one list\n  in for"
    )
