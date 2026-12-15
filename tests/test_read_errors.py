"""`read:` of a file that cannot be read as text."""

import os
from pathlib import Path

import pytest

from pdl.pdl import InterpreterConfig, exec_str
from pdl.pdl_ast import PDLRuntimeError


def read_error(tmp_path: Path, name: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc_info:
        exec_str(f"read: {name}\n", InterpreterConfig(cwd=tmp_path))
    return exc_info.value.message


def test_missing_file(tmp_path):
    message = read_error(tmp_path, "nofile.txt")
    assert message == f"cannot read `{tmp_path / 'nofile.txt'}`: no such file"


def test_directory(tmp_path):
    (tmp_path / "sub").mkdir()
    message = read_error(tmp_path, "sub")
    assert message == f"cannot read `{tmp_path / 'sub'}`: it is a directory, not a file"


def test_not_utf8(tmp_path):
    (tmp_path / "data.bin").write_bytes(b"\xff\xfe\x00")
    message = read_error(tmp_path, "data.bin")
    assert message == f"cannot read `{tmp_path / 'data.bin'}`: it is not UTF-8 text"


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="root ignores file permissions"
)
def test_permission_denied(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("hi")
    secret.chmod(0)
    message = read_error(tmp_path, "secret.txt")
    assert message == f"cannot read `{secret}`: permission denied"


def test_a_readable_file_is_unchanged(tmp_path):
    (tmp_path / "hello.txt").write_text("Hello\n")
    assert exec_str("read: hello.txt\n", InterpreterConfig(cwd=tmp_path)) == "Hello\n"
