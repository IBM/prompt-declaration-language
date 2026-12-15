"""`pdl --debug`: the Python traceback behind a diagnostic, printed after it."""

import sys

import pytest

from pdl import pdl
from pdl.pdl_interpreter import DEBUG_HEADER, empty_scope, generate

CODE_ERROR = "tests/errors/corpus/E-CODE-001/prog.pdl"
PARSE_ERROR = "tests/errors/corpus/E-LINT-001/prog.pdl"


def test_debug_prints_the_wrapped_exception_after_the_diagnostic(capsys):
    assert generate(CODE_ERROR, None, empty_scope, None, debug=True) == 1
    err = capsys.readouterr().err
    diagnostic, header, trace = err.partition(DEBUG_HEADER)
    assert header
    assert "code block raised ZeroDivisionError: division by zero" in diagnostic
    assert "Traceback" not in diagnostic
    # The user's code is in the frames, under the name `pdl` gives it.
    assert 'File "<code-block>", line 1' in trace
    assert trace.rstrip().endswith("ZeroDivisionError: division by zero")


def test_debug_prints_the_traceback_of_a_parse_error(capsys):
    assert generate(PARSE_ERROR, None, empty_scope, None, debug=True) == 1
    diagnostic, header, trace = capsys.readouterr().err.partition(DEBUG_HEADER)
    assert "Field not allowed: parameterss" in diagnostic
    assert header
    assert "PDLParseError" in trace


@pytest.mark.parametrize("program", [CODE_ERROR, PARSE_ERROR])
def test_without_debug_there_is_no_traceback(capsys, program):
    assert generate(program, None, empty_scope, None) == 1
    err = capsys.readouterr().err
    assert DEBUG_HEADER not in err
    assert "Traceback" not in err


def test_the_cli_passes_debug_through(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["pdl", "--debug", CODE_ERROR])
    assert pdl.main() == 1
    assert DEBUG_HEADER in capsys.readouterr().err


def test_debug_covers_an_initial_scope_error(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["pdl", "--debug", "-d", "[1", CODE_ERROR])
    assert pdl.main() == 1
    diagnostic, header, trace = capsys.readouterr().err.partition(DEBUG_HEADER)
    assert "--data:1:3 - not valid YAML" in diagnostic
    assert header
    assert "Traceback" in trace
