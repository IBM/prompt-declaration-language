"""How errors and warnings are printed: the `note:` naming the `call:`,
`include:` or `lang: pdl` block an error was reached through, a diagnostic
after partial streamed output, and the deprecated type name warning."""

import sys

import pytest

from pdl import pdl
from pdl.pdl import exec_str
from pdl.pdl_ast import PdlLocationType
from pdl.pdl_interpreter import empty_scope, generate
from pdl.pdl_location_utils import with_chain_note


def stderr_of(tmp_path, capsys, program: str, **files: str) -> str:
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    (tmp_path / "prog.pdl").write_text(program)
    assert generate(tmp_path / "prog.pdl", None, empty_scope, None) == 1
    return capsys.readouterr().err.replace(f"{tmp_path}/", "")


# notes


def test_an_error_in_a_function_names_the_call(tmp_path, capsys):
    err = stderr_of(
        tmp_path,
        capsys,
        "defs:\n"
        "  f:\n"
        "    function: {}\n"
        '    return: "${ nope }"\n'
        "text:\n"
        "  - call: ${ f }\n",
    )
    assert err == (
        "prog.pdl:4:5 - Error during the evaluation of ${ nope }: "
        "'nope' is undefined\n"
        "  in defs.f.return\n"
        "  note: called from prog.pdl:6:5 (in text[0].call)\n"
    )


def test_each_call_level_adds_a_note_and_a_repeated_one_is_left_out(tmp_path, capsys):
    err = stderr_of(
        tmp_path,
        capsys,
        "defs:\n"
        "  f:\n"
        "    function:\n"
        "      n: integer\n"
        "    return:\n"
        "      if: ${ n < 3 }\n"
        "      then:\n"
        "        call: ${ f }\n"
        "        args:\n"
        "          n: ${ n + 1 }\n"
        "      else: ${ nope }\n"
        "call: ${ f }\n"
        "args:\n"
        "  n: 0\n",
    )
    assert err.splitlines()[2:] == [
        "  note: called from prog.pdl:8:9 (in defs.f.return.then.call)",
        "  note: called from prog.pdl:12:1 (in call)",
    ]


def test_an_error_in_an_included_file_names_the_include(tmp_path, capsys):
    err = stderr_of(
        tmp_path,
        capsys,
        "text:\n  - include: child.pdl\n",
        **{"child.pdl": 'text: "${ nope }"\n'},
    )
    assert err.splitlines()[-1] == (
        "  note: included by prog.pdl:2:5 (in text[0].include)"
    )


def test_a_note_follows_an_excerpt_after_a_blank_line(tmp_path, capsys):
    err = stderr_of(
        tmp_path,
        capsys,
        "defs:\n"
        "  f:\n"
        "    function: {}\n"
        "    return:\n"
        "      lang: python\n"
        '      code: "result = 1/0"\n'
        "text:\n"
        "  - call: ${ f }\n",
    )
    assert err.endswith(
        "       |          ^^^\n"
        "\n"
        "  note: called from prog.pdl:8:5 (in text[0].call)\n"
    )


def test_an_error_in_a_lang_pdl_program_is_not_a_repr(tmp_path, capsys):
    err = stderr_of(tmp_path, capsys, "lang: pdl\ncode: \"text: ${ '${' } nope }\"\n")
    assert "PDLRuntimeError(" not in err
    lines = err.splitlines()
    assert lines[0].endswith(
        "- Error during the evaluation of ${ nope }: 'nope' is undefined"
    )
    assert lines[-1] == (
        "  note: in the program run by `lang: pdl` at prog.pdl:2:1 (in code)"
    )


@pytest.mark.parametrize(
    "message, expected",
    [
        ("head", "head\n  note: called from f.pdl:3:5 (in call)"),
        (
            "head\n  note: called from g.pdl:1:1",
            "head\n  note: called from g.pdl:1:1\n"
            "  note: called from f.pdl:3:5 (in call)",
        ),
        (
            "head\n\ncode:1 | x\n       | ^",
            "head\n\ncode:1 | x\n       | ^\n\n"
            "  note: called from f.pdl:3:5 (in call)",
        ),
        (
            "head\n  note: called from f.pdl:3:5 (in call)",
            "head\n  note: called from f.pdl:3:5 (in call)",
        ),
    ],
)
def test_with_chain_note(message, expected):
    loc = PdlLocationType(file="f.pdl", path=["call"], line=3, col=5)
    assert with_chain_note(message, "called from", loc) == expected


def test_no_note_without_a_known_line():
    loc = PdlLocationType(file="f.pdl", path=["call"], line=0)
    assert with_chain_note("head", "called from", loc) == "head"
    assert with_chain_note("head", "called from", None) == "head"


# streamed output


def run_cli(monkeypatch, capsys, *argv: str) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["pdl", *argv])
    code = pdl.main()
    out, err = capsys.readouterr()
    return code, out, err


def test_a_diagnostic_starts_on_a_line_of_its_own(tmp_path, monkeypatch, capsys):
    program = tmp_path / "prog.pdl"
    program.write_text('text:\n  - "partial output"\n  - "${ nope }"\n')
    code, out, err = run_cli(monkeypatch, capsys, "--stream", "result", str(program))
    assert code == 1
    assert out == "partial output\n"
    assert err.startswith(f"{program}:3:5 - Error during the evaluation")


def test_streamed_output_that_succeeds_is_unchanged(tmp_path, monkeypatch, capsys):
    program = tmp_path / "prog.pdl"
    program.write_text('text:\n  - "a"\n  - "b\\n"\n')
    assert run_cli(monkeypatch, capsys, "--stream", "result", str(program)) == (
        0,
        "ab\n\n",
        "",
    )
    # The run ended on a line of its own: a failing run after it adds nothing.
    program.write_text('text: "${ nope }"\n')
    code, out, _ = run_cli(monkeypatch, capsys, "--stream", "result", str(program))
    assert (code, out) == (1, "")


# deprecated type names

TWO_CALLS = """
defs:
  f:
    function:
      a: str
    return: "${ a }"
text:
  - call: ${ f }
    args: {a: x}
  - call: ${ f }
    args: {a: y}
"""


def test_a_deprecated_type_name_is_reported_once_per_run(capsys):
    warning = "warning: `str` is a deprecated type name; write `string` instead.\n"
    for _ in range(2):
        assert exec_str(TWO_CALLS) == "xy"
        assert capsys.readouterr().err == warning
