"""Values a block cannot use, reported instead of a Python traceback:
`maxIterations:` that is not a count, a result that cannot be joined
`as: object`, and a function that calls itself without end."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_diagnostics import _found_value
from pdl.pdl_interpreter import RECURSION_LOC, empty_scope, generate


def error_of(program: str) -> PDLRuntimeError:
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str(program)
    return exc_info.value


# maxIterations


def test_repeat_with_max_iterations_that_is_a_string():
    exc = error_of('repeat: x\nmaxIterations: ${ "3" }\n')
    assert exc.message == (
        '`maxIterations:` should be an integer, but `"3"` is a string'
    )
    assert exc.loc is not None
    assert (exc.loc.line, exc.loc.col, exc.loc.path) == (2, 1, ["maxIterations"])


def test_map_with_max_iterations_that_is_a_number():
    exc = error_of("for:\n  i: [1, 2]\nmap: x\nmaxIterations: ${ 1.5 }\n")
    assert exc.message == (
        "`maxIterations:` should be an integer, but `1.5` is a number"
    )


@pytest.mark.parametrize(
    "program, result",
    [
        ("repeat: x\nmaxIterations: 2\n", "xx"),
        # `repeat` compares the count, which a number allows: unchanged.
        ("repeat: x\nmaxIterations: ${ 1.5 }\n", "xx"),
        ("for:\n  i: [1, 2, 3]\nmap: ${ i }\nmaxIterations: 2\n", "12"),
    ],
)
def test_usable_max_iterations_are_unchanged(program, result):
    assert exec_str(program) == result


# object


def test_object_item_that_is_not_a_mapping():
    exc = error_of("object:\n  - data: {a: 1}\n  - text: notanobject\n")
    assert exc.message == (
        "each item of `object:` should produce a mapping, "
        "but `notanobject` is a string"
    )
    assert exc.loc is not None
    assert (exc.loc.line, exc.loc.col, exc.loc.path) == (3, 5, ["object", "[1]"])


def test_iteration_joined_as_object_that_is_not_a_mapping():
    exc = error_of('for:\n  i: [1, 2]\nrepeat: "${ i }"\njoin:\n  as: object\n')
    assert exc.message == (
        "with `join: {as: object}`, each iteration should produce a mapping, "
        "but in iteration 1 `1` is an integer"
    )
    assert exc.loc is not None
    assert exc.loc.path == ["join"]


@pytest.mark.parametrize(
    "program, result",
    [
        ("object:\n  - data: {a: 1}\n  - data: {b: 2}\n", {"a": 1, "b": 2}),
        (
            'for:\n  i: [1, 2]\nrepeat:\n  data: {a: "${ i }"}\njoin:\n  as: object\n',
            {"a": 2},
        ),
    ],
)
def test_mappings_are_still_joined(program, result):
    assert exec_str(program) == result


# recursion

RECURSE = """
defs:
  f:
    function:
      n: integer
    return:
      if: ${ n < %s }
      then:
        call: ${ f }
        args:
          n: ${ n + 1 }
      else: ${ n }
call: ${ f }
args:
  n: 0
"""


def test_endless_recursion_is_reported_at_the_innermost_call(capsys, tmp_path):
    program = tmp_path / "rec.pdl"
    program.write_text(RECURSE % "n + 1")
    assert generate(program, None, empty_scope, None) == 1
    err = capsys.readouterr().err
    assert err == (
        f"{program}:8:7 - the program recursed too deeply and was stopped\n"
        "  in defs.f.return.then\n"
    )


def _at_depth(depth: int):
    """Run the endless program `depth` Python frames deeper than this one."""
    if depth:
        return _at_depth(depth - 1)
    with pytest.raises(RecursionError) as exc_info:
        exec_str(RECURSE % "n + 1")
    return getattr(exc_info.value, RECURSION_LOC).path


def test_the_innermost_call_is_reported_wherever_the_limit_is_reached():
    # The limit falls on a different line of the interpreter at each starting
    # depth, sometimes in an `args:` expression: it is the same call each time.
    paths = {tuple(_at_depth(depth)) for depth in range(30)}
    assert paths == {("defs", "f", "return", "then")}


def test_finite_recursion_is_unchanged():
    assert exec_str(RECURSE % "20") == 20


# the value as quoted in a message


@pytest.mark.parametrize(
    "value, text",
    [
        ("3", '`"3"` is a string'),
        ("true", '`"true"` is a string'),
        ("abc", "`abc` is a string"),
        ("x: 1", '`"x: 1"` is a string'),
        (3, "`3` is an integer"),
    ],
)
def test_a_string_that_reads_as_another_type_is_quoted(value, text):
    assert _found_value(value) == text
