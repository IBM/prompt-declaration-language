"""What `include:` and `import:` report when the file they name cannot be used.

The golden corpus pins one case of each (E-RUNTIME-001, E-RUNTIME-002,
E-RUNTIME-003); these pin the other branches of the diagnostic. Each test runs
a program from its own directory, the way `pdl prog.pdl` does, so the paths in
the messages are the relative ones a user sees.
"""

from pathlib import Path

import pytest

from pdl.pdl import exec_file
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_interpreter import empty_scope, exception_matches, generate


def flat(text: str) -> str:
    """The text with its prose wrapping collapsed."""
    return " ".join(text.split())


def run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: dict[str, str | bytes],
) -> str:
    """Write `files`, run `prog.pdl` from their directory, and return stderr."""
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert generate("prog.pdl", None, empty_scope, None) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    return err


def test_a_near_miss_import_is_suggested_without_the_suffix(
    tmp_path, monkeypatch, capsys
):
    err = run(
        tmp_path,
        monkeypatch,
        capsys,
        {"prog.pdl": "import: helpr\n", "helper.pdl": "defs: {}\n"},
    )
    assert err.startswith("prog.pdl:1:1 - cannot import `helpr`: no such file")
    assert "help: did you mean `import: helper`?" in err


def test_a_near_miss_include_keeps_the_path_as_written(tmp_path, monkeypatch, capsys):
    err = run(
        tmp_path,
        monkeypatch,
        capsys,
        {"prog.pdl": "include: lib/helpr.pdl\n", "lib/helper.pdl": "text: hi\n"},
    )
    assert "help: did you mean `include: lib/helper.pdl`?" in err


def test_an_import_of_a_file_without_the_suffix_explains_the_suffix(
    tmp_path, monkeypatch, capsys
):
    """The file is right there; `import:` appended `.pdl` and missed it."""
    err = flat(
        run(
            tmp_path,
            monkeypatch,
            capsys,
            {"prog.pdl": "import: data.yaml\n", "data.yaml": "a: 1\n"},
        )
    )
    assert "cannot import `data.yaml`: no such file `data.yaml.pdl`" in err
    assert "`data.yaml` exists, but `import:` reads only files whose names end" in err
    assert "rename it to `data.pdl` and write `import: data`." in err


def test_a_missing_directory_is_named(tmp_path, monkeypatch, capsys):
    err = flat(run(tmp_path, monkeypatch, capsys, {"prog.pdl": "import: lib/helper\n"}))
    assert "The directory `lib/` does not exist." in err


def test_the_programs_in_the_directory_are_offered(tmp_path, monkeypatch, capsys):
    err = flat(
        run(
            tmp_path,
            monkeypatch,
            capsys,
            {
                "prog.pdl": "include: lib/zzzzzz.pdl\n",
                "lib/one.pdl": "text: 1\n",
                "lib/two.pdl": "text: 2\n",
            },
        )
    )
    assert "The directory `lib/` contains `one.pdl`, `two.pdl`." in err
    assert "help: name one of them, e.g. `include: lib/one.pdl`." in err


def test_a_directory_names_a_program_inside_it(tmp_path, monkeypatch, capsys):
    err = flat(
        run(
            tmp_path,
            monkeypatch,
            capsys,
            {"prog.pdl": "import: lib\n", "lib.pdl/main.pdl": "defs: {}\n"},
        )
    )
    assert "cannot import `lib`: `lib.pdl` is a directory, not a file" in err
    assert "help: name a program inside it, e.g. `import: lib/main`." in err


def test_a_path_written_from_the_including_file_is_respelled(
    tmp_path, monkeypatch, capsys
):
    """Paths resolve from the top-level program's directory, for every file."""
    err = flat(
        run(
            tmp_path,
            monkeypatch,
            capsys,
            {
                "prog.pdl": "include: sub/a.pdl\n",
                "sub/a.pdl": "include: b.pdl\n",
                "sub/b.pdl": "text: hi\n",
            },
        )
    )
    assert err.startswith("sub/a.pdl:1:1 - cannot include `b.pdl`: no such file")
    assert "`sub/b.pdl` exists, next to the file that contains this" in err
    assert "help: did you mean `include: sub/b.pdl`?" in err


def test_the_top_level_program_is_never_offered_to_a_file_it_includes(
    tmp_path, monkeypatch, capsys
):
    """Naming `prog.pdl` from a file `prog.pdl` included would be a cycle."""
    err = flat(
        run(
            tmp_path,
            monkeypatch,
            capsys,
            {"prog.pdl": "include: sub/a.pdl\n", "sub/a.pdl": "include: prgo.pdl\n"},
        )
    )
    assert "The directory contains `prog.pdl`." in err
    assert "did you mean" not in err and "name one of them" not in err
    assert "paths are resolved from the current directory, not from the" in err


def test_an_import_that_is_not_utf8_is_located_in_the_imported_file(
    tmp_path, monkeypatch, capsys
):
    err = run(
        tmp_path,
        monkeypatch,
        capsys,
        {"prog.pdl": "import: lib\n", "lib.pdl": b'defs:\n  x: "\xff"\n'},
    )
    assert err.startswith(
        "prog.pdl:1:1 - cannot import `lib`: it is not a valid PDL program\n\n"
    )
    assert "lib.pdl:2:7 - not valid UTF-8: byte 0xff" in err


def test_an_import_that_is_not_yaml_quotes_the_yaml_error(
    tmp_path, monkeypatch, capsys
):
    err = run(
        tmp_path,
        monkeypatch,
        capsys,
        {"prog.pdl": "import: lib\n", "lib.pdl": 'defs:\n  x: "open\n'},
    )
    assert "cannot import `lib`: it is not a valid PDL program" in err
    assert "lib.pdl:3:1 - not valid YAML: a quoted string is never closed" in err


def test_a_missing_file_is_still_its_os_error_underneath(tmp_path, monkeypatch):
    """`retry` matches on the causes of a runtime error; the read failure is one."""
    (tmp_path / "prog.pdl").write_text("include: nope.pdl\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PDLRuntimeError) as caught:
        exec_file("prog.pdl")
    assert exception_matches(caught.value, (FileNotFoundError,))
    assert isinstance(caught.value.source_exception, FileNotFoundError)
