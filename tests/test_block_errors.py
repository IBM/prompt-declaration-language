"""Errors of `call:`, `get:`, `lang: jinja` and `import:` blocks, and of `--trace`."""

import pytest

from pdl.pdl import exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_interpreter import empty_scope, generate
from pdl.pdl_utils import write_trace

F = "  f:\n    function: {a: string}\n    return: ${ a }\n"


def message_of(program: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str(program)
    return exc_info.value.message


# call:


def test_call_of_a_value_that_is_not_a_function():
    assert message_of("defs:\n  x:\n    data: [1, 2]\ncall: ${ x }\n") == (
        "`call:` should be a function, but `[1, 2]` is a list"
    )


def test_call_of_a_function_name_suggests_the_expression():
    assert message_of("defs:\n" + F + "call: f\nargs: {a: x}\n") == (
        "`call:` should be a function, but `f` is a string\n"
        "\n"
        "  help: write the function as an expression: call: ${ f }"
    )


def test_call_of_a_string_that_names_no_function_has_no_help():
    assert "help:" not in message_of("call: f\n")


def test_call_with_several_argument_errors_names_the_call():
    message = message_of("defs:\n" + F + "call: ${ f }\nargs: {b: 1}\n")
    assert message.startswith(
        "the arguments of `call: ${ f }` do not match its `function:` signature:\n"
    )
    assert "the arguments lack the required `a`" in message
    assert "Field not allowed: b" in message


def test_call_with_one_argument_error_reports_it_alone():
    assert message_of("defs:\n" + F + "call: ${ f }\nargs: {a: 1}\n") == (
        "`a:` should be a string, but `1` is an integer\n  in args.a"
    )


# get:


@pytest.mark.parametrize(
    "get, message",
    [
        ("pesron", "`get:` names `pesron`, which is not defined"),
        ("persn.name", "`get:` names `persn`, which is not defined"),
        ("persn['name']", "`get:` names `persn`, which is not defined"),
    ],
)
def test_get_of_an_undefined_variable(get, message):
    program = "defs:\n  person:\n    data: {name: Ada}\n" f'text:\n- get: "{get}"\n'
    assert message_of(program) == message + "\n\n  help: did you mean `person`?"


def test_get_without_a_close_name_has_no_help():
    assert (
        message_of("text:\n- get: zzz\n") == "`get:` names `zzz`, which is not defined"
    )


def test_get_of_a_missing_key_is_an_expression_error():
    program = "defs:\n  person:\n    data: {name: Ada}\ntext:\n- get: person.nmae\n"
    assert message_of(program) == (
        "Error during the evaluation of ${ person.nmae }: "
        "the mapping has no key `nmae`"
    )


@pytest.mark.parametrize(
    "program, result",
    [
        ("defs:\n  x: 1\nget: x\n", 1),
        ("defs:\n  p:\n    data: {name: Ada}\nget: p.name\n", "Ada"),
        # Jinja's own globals are found as before.
        ("get: range\n", range),
    ],
)
def test_valid_gets_are_unchanged(program, result):
    assert exec_str(program, output="result") == result


# lang: jinja


def test_jinja_syntax_error():
    assert message_of('lang: jinja\ncode: "{{ name "\n') == (
        "`lang: jinja` template is not valid: "
        "unexpected end of template, expected 'end of print statement'."
    )


def test_jinja_render_error():
    assert message_of('lang: jinja\ncode: "{{ name.first }}"\n') == (
        "`lang: jinja` template raised UndefinedError: 'name' is undefined"
    )


def test_jinja_parameters_error_is_reported_as_an_expression_error():
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str('lang: jinja\ncode: "hi"\nparameters: ${ nope }\n')
    assert exc_info.value.message == (
        "Error during the evaluation of ${ nope }: 'nope' is undefined"
    )
    assert exc_info.value.loc is not None
    assert exc_info.value.loc.path[-1] == "parameters"


def test_valid_jinja_is_unchanged():
    assert exec_str("defs:\n  name: Ada\nlang: jinja\ncode: '{{ name }}'\n") == "Ada"


# expressions


def test_a_syntax_error_has_no_jinja_frame():
    assert message_of("text: \"${ 'a' | nosuchfilter }\"\n") == (
        "Syntax error in ${ 'a' | nosuchfilter }: No filter named 'nosuchfilter'."
    )


# import:


def test_an_error_in_an_imported_file_names_the_import(tmp_path, capsys):
    (tmp_path / "lib.pdl").write_text('defs:\n  greeting: ${ nope }\ntext: ""\n')
    (tmp_path / "prog.pdl").write_text(
        "defs:\n  lib:\n    import: lib\ntext: ${ lib.greeting }\n"
    )
    assert generate(tmp_path / "prog.pdl", None, empty_scope, None) == 1
    err = capsys.readouterr().err.replace(f"{tmp_path}/", "")
    assert err == (
        "lib.pdl:2:3 - Error during the evaluation of ${ nope }: "
        "'nope' is undefined\n"
        "  in defs.greeting\n"
        "  note: imported by prog.pdl:3:5 (in defs.lib.import)\n"
    )


# --trace


def test_a_trace_that_cannot_be_written(tmp_path, capsys):
    trace = exec_str("text: hi\n", output="all")["trace"]
    write_trace(tmp_path / "missing" / "t.json", trace)
    assert capsys.readouterr().err == (
        f"could not write the trace to `{tmp_path}/missing/t.json`: "
        "no such file or directory\n"
    )
