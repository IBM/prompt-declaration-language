"""`pdl --debug`: the Python traceback behind a diagnostic, printed after it, and
each failed attempt of a block that is retried."""

import sys

import pytest

from pdl import pdl
from pdl.pdl import InterpreterConfig, exec_str
from pdl.pdl_interpreter import DEBUG_HEADER, empty_scope, generate
from pdl.pdl_interpreter_state import ScopeType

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
    assert generate(program, None, counter(), None) == 1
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


RETRY = """
lang: python
retry: %s
code: |
  attempts.append(1)
  n = len(attempts)
  if n < %d:
      raise ValueError(f"attempt {n} failed")
  result = f"ok on attempt {n}"
"""


def counter() -> ScopeType:
    return ScopeType({"attempts": []})


def test_debug_reports_each_failed_attempt(capsys, tmp_path):
    program = tmp_path / "retry.pdl"
    program.write_text(RETRY % (2, 3))
    assert generate(program, None, counter(), None, debug=True) == 0
    out, err = capsys.readouterr()
    assert out == "ok on attempt 3\n"
    attempts = err.split("--- debug: ")[1:]
    assert len(attempts) == 2
    assert attempts[0].startswith("attempt 1 of 3 failed, retrying ---\n")
    assert f"{program}:4:1 - code block raised ValueError: attempt 1 failed" in err
    assert attempts[1].startswith("attempt 2 of 3 failed, retrying ---\n")
    assert "attempt 2 failed" in attempts[1]


def test_debug_reports_failed_attempts_before_the_last_error(capsys, tmp_path):
    program = tmp_path / "retry.pdl"
    program.write_text(RETRY % (1, 5))
    assert generate(program, None, counter(), None, debug=True) == 1
    err = capsys.readouterr().err
    attempts, header, _ = err.partition(DEBUG_HEADER)
    assert header
    assert "attempt 1 of 2 failed, retrying ---" in attempts
    assert "attempt 2 of 2" not in attempts
    assert attempts.rstrip().splitlines()[-1].strip().startswith("|")
    assert "ValueError: attempt 2 failed" in attempts


def test_retries_are_silent_without_debug(capsys, tmp_path):
    program = tmp_path / "retry.pdl"
    program.write_text(RETRY % (2, 3))
    assert generate(program, None, counter(), None) == 0
    out, err = capsys.readouterr()
    assert out == "ok on attempt 3\n"
    assert err == ""


def test_the_api_takes_debug_in_its_config(capsys):
    config = InterpreterConfig(debug=True)
    assert exec_str(RETRY % (-1, 3), config, counter()) == "ok on attempt 3"
    err = capsys.readouterr().err
    assert "--- debug: attempt 1 failed, retrying ---" in err
    assert "--- debug: attempt 2 failed, retrying ---" in err
