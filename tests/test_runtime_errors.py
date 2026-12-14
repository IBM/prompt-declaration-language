import pytest

from pdl.pdl import exec_str
from pdl.pdl_interpreter import PDLRuntimeError


def test_jinja_undefined():
    prog_str = """
${ x }
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Error during the evaluation of ${ x }: 'x' is undefined"
    )


def test_jinja_access():
    prog_str = """
${ {}['x'] }
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Error during the evaluation of ${ {}['x'] }: 'dict object' has no attribute 'x'"
    )


def test_jinja_syntax():
    prog_str = """
${ {}[ }
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Syntax error in ${ {}[ }: unexpected '}', expected ']'"
    )


def test_parser_jsonl():
    prog_str = """
text: "{ x: 1 + 1 }"
parser: jsonl
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert str(exc.value.message) == (
        "`parser: jsonl` could not parse line 1 of the block's output\n"
        "\n"
        "output:1 | { x: 1 + 1 }\n"
        "         |   ^ Expecting property name enclosed in double quotes"
    )


def test_parser_regex():
    prog_str = """
text: "Hello"
parser:
  regex: "("
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert str(exc.value.message) == (
        "`regex:` is not a valid regular expression\n"
        "\n"
        "regex:1 | (\n"
        "        | ^ missing ), unterminated subpattern\n"
        "\n"
        "  help: close the group, or write `regex: '\\('` to match a `(`."
    )


def test_type_result():
    prog_str = """
text: "Hello"
spec: integer
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Type errors during spec checking:\n<program>:3:1 - the block's result should be an integer, but `Hello` is a string\n  in spec"
    )


def test_get():
    prog_str = """
text:
- "Hello"
- get: x
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Error during the evaluation of ${ x }: 'x' is undefined"
    )


def test_call_undefined():
    prog_str = """
call: "${ f }"
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Error during the evaluation of ${ f }: 'f' is undefined"
    )


def test_call_bad_name():
    prog_str = """
call: ${ ( f }
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Syntax error in ${ ( f }: unexpected '}', expected ')'"
    )


def test_call_bad_args():
    prog_str = """
defs:
    f:
      function:
        x: integer
      return: Hello
call: ${ f }
args:
    x: ${ (x }
"""
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog_str)
    assert (
        str(exc.value.message)
        == "Syntax error in ${ (x }: unexpected '}', expected ')'"
    )


def test_a_function_that_recurses_without_end_fails():
    """Stands in for corpus entry E-RUNTIME-015, whose transcript is skipped.

    Where Python's recursion limit trips differs between versions, so the text
    is not stable enough for a golden. What is stable, and what this pins, is
    that the run fails rather than hanging or succeeding.
    """
    prog_str = """
defs:
  f:
    function:
      n: integer
    return:
      call: ${ f }
      args:
        n: ${ n + 1 }
call: ${ f }
args:
  n: 0
"""
    with pytest.raises(Exception):
        exec_str(prog_str)
