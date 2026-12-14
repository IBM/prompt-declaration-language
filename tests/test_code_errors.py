"""Diagnostics for `code:` blocks: Python that raises, or never sets `result`,
and commands that fail.

A Python failure is located at the block's `code` key and shows the line of the
block's own code that raised, in a `code:N` row, instead of a traceback.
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


def python(code: str, before: str = "") -> str:
    body = "".join(f"  {line}\n" for line in code.split("\n"))
    return f"{before}lang: python\ncode: |\n{body}"


def test_the_raising_line_is_shown_with_its_expression():
    assert run_error(python("x = 1\nresult = x / 0")) == (
        "<program>:2:1 - code block raised ZeroDivisionError: division by zero"
        "\n  in code"
        "\n"
        "\ncode:2 | result = x / 0"
        "\n       |          ^^^^^"
    )


def test_a_frame_inside_a_function_names_it():
    message = run_error(python("def f(x):\n    return x[3]\nresult = f([1])"))
    assert "code:2 |     return x[3]\n       |            ^^^^ in `f`" in message


def test_a_syntax_error_points_at_the_token():
    assert run_error(python("result = 1 +* 2")) == (
        "<program>:2:1 - code block has a syntax error: invalid syntax"
        "\n  in code"
        "\n"
        "\ncode:1 | result = 1 +* 2"
        "\n       |             ^"
    )


def test_a_non_ascii_line_keeps_the_caret_under_its_token():
    message = run_error(python("s = 'héllo'; result = s + 1"))
    assert "code:1 | s = 'héllo'; result = s + 1\n" in message
    assert message.endswith("|                       ^^^^^")


def test_a_misspelt_name_gets_a_near_miss():
    prog = python("result = questoin", before="defs:\n  question: hi\n")
    assert run_error(prog).endswith("help: did you mean `question`?")


def test_a_missing_module_says_where_to_install_it():
    message = run_error(python("import nosuchmodule_xyz\nresult = 1"))
    assert message.endswith(
        "help: install `nosuchmodule_xyz` in the Python environment that runs `pdl`."
    )


def test_an_exception_from_a_library_names_where_it_was_raised():
    message = run_error(python("import json\nresult = json.loads('{')"))
    assert "code:2 | result = json.loads('{')" in message
    assert "note: raised inside `" in message
    assert "in `decoder.py`." in message


def test_an_exception_from_another_blocks_function_is_named_not_shown():
    """The other block's line numbers must not be read against this block."""
    prog = (
        "text:\n"
        "- lang: python\n"
        "  code: |\n"
        "    def embed(text):\n"
        "        return 1 / 0\n"
        "    PDL_SESSION.embed2 = embed\n"
        "    result = ''\n"
        "- lang: python\n"
        "  code: |\n"
        "    key = 'k'\n"
        "    other = key.upper()\n"
        "    result = PDL_SESSION.embed2(key)\n"
    )
    message = run_error(prog)
    assert "code:3 | result = PDL_SESSION.embed2(key)" in message
    assert message.endswith(
        "note: raised inside `embed`, line 2 of another `code:` block."
    )


def test_a_long_message_moves_off_the_header_and_is_bounded():
    message = run_error(python("raise ValueError('word ' * 500)"))
    header = message.split("\n", 1)[0]
    assert header.endswith("code block raised ValueError")
    assert message.endswith(" ...")
    assert len(message) < 1000


def test_an_exception_whose_str_raises_still_gets_a_message():
    code = "class E(Exception):\n    def __str__(self):\n        raise RuntimeError()\nraise E()"
    assert run_error(python(code)).startswith(
        "<program>:2:1 - code block raised E\n  in code"
    )


def test_code_that_is_not_text():
    assert run_error("lang: python\ncode: 42\n") == (
        "<program>:2:1 - `code:` should be a string, but `42` is an integer"
        "\n  in code"
    )


@pytest.mark.parametrize(
    "code, help_line",
    [
        ("print('hi')", "help: assign the value instead of printing it: result = 'hi'"),
        ("answer = 42", "help: assign `answer` to `result`: result = answer"),
        ("a = 1\nresults = 2", "help: did you mean `result` instead of `results`?"),
        ("a = 1\nb = 2", ""),
        ("pass", ""),
    ],
)
def test_a_block_that_never_assigns_result(code, help_line):
    expected = (
        "<program>:2:1 - code block finished without assigning `result`\n  in code"
    )
    if help_line:
        expected += "\n\n  " + help_line
    assert run_error(python(code)) == expected


def test_the_traceback_a_block_formats_itself_is_unchanged():
    """`<code-block>` is visible to user code, so it is still the file name."""
    code = (
        "import traceback\n"
        "try:\n"
        "    1/0\n"
        "except Exception:\n"
        "    result = traceback.format_exc().splitlines()[1]"
    )
    assert exec_str(python(code)) == '  File "<code-block>", line 3, in <module>'


def test_a_command_that_fails_names_its_status():
    assert run_error("lang: command\ncode: /bin/sh -c 'exit 7'\n") == (
        "<program>:1:1 - command `/bin/sh` exited with status 7"
    )


def test_args_that_fail_name_their_status():
    assert run_error("args: ['/bin/sh', '-c', 'exit 3']\n") == (
        "<program>:1:1 - command `/bin/sh` exited with status 3"
    )


def test_a_command_that_does_not_exist():
    assert run_error("lang: command\ncode: nosuchcommand_xyz --flag\n") == (
        "<program>:1:1 - command not found: `nosuchcommand_xyz`"
    )
