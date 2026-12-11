"""Execution and normalization for the PDL error-case corpus.

Every corpus entry is a directory under ``corpus/`` named after an error ID
(see ``README.md``). It contains

``case.json``
    How to run the reproducer, and what exit code to expect.
``prog.pdl``
    The reproducer. Any sibling files in the directory are copied alongside it,
    which is how ``include``/``import`` cases get their second file.
``expected.txt``
    The golden. A normalized transcript of exit code, stdout and stderr.

The run is deliberately hostile to nondeterminism: a fixed hash seed, a fixed
``TZ``, a scrubbed environment, a private working directory, and no network. See
``sitecustomize_stub/sitecustomize.py`` for the offline enforcement.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HARNESS_DIR = Path(__file__).parent
CORPUS_DIR = HARNESS_DIR / "corpus"
STUB_DIR = HARNESS_DIR / "sitecustomize_stub"
REPO_ROOT = HARNESS_DIR.parent.parent

TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class Case:  # pylint: disable=too-many-instance-attributes
    """A single corpus entry. A data container, so the field count is the point."""

    id: str
    directory: Path
    title: str
    entry: str = "pdl"
    argv: tuple[str, ...] = ("--stream", "none", "prog.pdl")
    env: dict[str, str] = field(default_factory=dict)
    cwd: str = ""
    """Subdirectory of the work directory to run in. Needed by entries that turn
    on where the tool thinks the project root is (see ``E-LINT-004``)."""
    expect_exit: int | None = 1
    traceback_expected: bool = False
    """The output is known to expose a Python traceback today.

    `test_no_traceback` asserts that no entry does, and marks one with this flag
    as an expected failure instead. When a fix removes the traceback, that test
    fails until the flag is removed, so the fix is recorded here too.
    """
    unstable_order: bool = False
    """The output is known to change order with Python's hash seed today.

    The harness pins `PYTHONHASHSEED`, which keeps the golden stable but would
    hide the instability; `test_order_instability_is_real` checks the flag is
    still true.
    """
    skip: str = ""

    @property
    def golden_path(self) -> Path:
        return self.directory / "expected.txt"


def load_cases() -> list[Case]:
    """Load every corpus entry, ordered by ID."""
    cases = []
    for case_file in sorted(CORPUS_DIR.glob("*/case.json")):
        spec: dict[str, Any] = json.loads(case_file.read_text(encoding="utf-8"))
        directory = case_file.parent
        cases.append(
            Case(
                id=spec.get("id", directory.name),
                directory=directory,
                title=spec["title"],
                entry=spec.get("entry", "pdl"),
                argv=tuple(spec.get("argv", ["--stream", "none", "prog.pdl"])),
                env=spec.get("env", {}),
                cwd=spec.get("cwd", ""),
                expect_exit=spec.get("expect_exit", 1),
                traceback_expected=spec.get("traceback_expected", False),
                unstable_order=spec.get("unstable_order", False),
                skip=spec.get("skip", ""),
            )
        )
    return cases


def _entry_point(entry: str) -> list[str]:
    """Resolve a console-script name to an argv prefix.

    The installed console script is used rather than ``python -m``, because that
    is what a user runs. ``python-m-pdl`` exists for the one entry that pins the
    module entry point's own exit code (``E-CLI-005``).
    """
    match entry:
        case "pdl" | "pdl-lint":
            script = Path(sys.executable).parent / entry
            if script.exists():
                return [str(script)]
            resolved = shutil.which(entry)
            if resolved is None:
                raise RuntimeError(
                    f"console script {entry!r} not found; "
                    "install the package with `pip install -e .` first"
                )
            return [resolved]
        case "python-m-pdl":
            return [sys.executable, "-m", "pdl.pdl"]
        case _:
            raise ValueError(f"unknown corpus entry point: {entry!r}")


def build_env(case: Case, hash_seed: str = "0") -> dict[str, str]:
    """A minimal, reproducible environment for one run.

    Everything that could reach the network or vary between machines is either
    dropped or pinned. ``PYTHONPATH`` points at the stub directory so that
    ``sitecustomize`` is imported before any PDL code runs.
    """
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONPATH": str(STUB_DIR),
        "PYTHONHASHSEED": hash_seed,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        # Keep provider SDKs from finding real credentials even if the guard
        # were bypassed; also keeps litellm quiet and deterministic.
        "LITELLM_LOG": "ERROR",
        "NO_COLOR": "1",
        "PDL_ERROR_CORPUS": "1",
    }
    env.update(case.env)
    return env


def run_case(case: Case, workdir: Path, hash_seed: str = "0") -> str:
    """Run one corpus entry in ``workdir`` and return its normalized transcript."""
    for src in sorted(case.directory.iterdir()):
        if src.name in ("case.json", "expected.txt"):
            continue
        if src.is_dir():
            shutil.copytree(src, workdir / src.name)
        else:
            shutil.copy2(src, workdir / src.name)

    rundir = workdir / case.cwd if case.cwd else workdir
    # `{WORKDIR}` lets a case name an absolute path without hard-coding one.
    # E-LINT-004 needs it: the linter's "outside the project root" branch is
    # only reachable via an absolute path, because `Path.absolute()` does not
    # resolve `..` and so every relative path looks like it is inside the root.
    resolved_argv = [
        arg.replace("{WORKDIR}", str(workdir.resolve())) for arg in case.argv
    ]
    argv = _entry_point(case.entry) + resolved_argv
    try:
        proc = subprocess.run(  # nosec B603
            argv,
            cwd=rundir,
            env=build_env(case, hash_seed),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        exit_code: int | str = proc.returncode
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        exit_code = f"TIMEOUT after {TIMEOUT_SECONDS}s"
        stdout = exc.stdout.decode("utf-8", "replace") if exc.stdout else ""
        stderr = exc.stderr.decode("utf-8", "replace") if exc.stderr else ""

    return transcript(exit_code, stdout, stderr, workdir)


def transcript(exit_code: int | str, stdout: str, stderr: str, workdir: Path) -> str:
    """Render exit code, stdout and stderr as one normalized golden document."""
    sections = [
        f"$ exit: {exit_code}",
        "",
        "--- stdout ---",
        normalize(stdout, workdir),
        "--- stderr ---",
        normalize(stderr, workdir),
    ]
    return "\n".join(sections).rstrip() + "\n"


_SUBSTITUTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Python object addresses.
    (re.compile(r"0x[0-9a-fA-F]{6,}"), "0xADDR"),
    # Durations and timings, in whatever unit they appear.
    (re.compile(r"\b\d+\.\d+(s|ms|us|ns)\b"), "<DURATION>"),
    (re.compile(r"\b\d{10,}\b"), "<NANOS>"),
    # Temporary directories that escaped the workdir substitution.
    (re.compile(r"/tmp/[A-Za-z0-9_./-]+"), "<TMP>"),
    # LiteLLM appends a provider-documentation paragraph whose wording drifts
    # between releases; the first line carries the actual diagnosis.
    (
        re.compile(r"\n ?Pass model as E\.g\..*?(?=\n\S|\n*\Z)", re.DOTALL),
        "\n<LITELLM PROVIDER HELP>",
    ),
    # Line numbers inside traceback frames, from any file.
    #
    # Keeping them would make every edit to `pdl_interpreter.py` renumber the
    # frames in every golden that still shows a traceback through it, so a
    # change to one error would churn the goldens of unrelated ones. The file
    # and the function name stay; only the number goes.
    #
    # Two deliberate exclusions:
    #
    # Only frames naming a real path (one containing `/`) are normalized.
    # Pseudo-files keep their numbers, because `File "<code-block>", line 1`
    # names the line of the *user's own code* that failed -- that is diagnostic
    # content, it is stable, and a change to it must show up in the golden.
    #
    # Anchored on the `File "...", line N` frame form. PyYAML writes diagnostic
    # content as `in "...", line N, column M`, the real location of the user's
    # error, which must never be normalized.
    (
        re.compile(r'(File "[^"]*/[^"]*", line )\d+'),
        r"\1<LINE>",
    ),
    # Python 3.13 renamed `re.error` to `re.PatternError` (the old name is an
    # alias), and a message that prints the exception's repr shows the class
    # name. One spelling, so the golden does not depend on the version.
    (re.compile(r"\bPatternError\("), "error("),
    # A raw pydantic dump names a generic model by its type parameter, which
    # Python 3.11 prints as `~ExpressionTypeT` and later versions as `TypeVar`.
    (re.compile(r"(LocalizedExpression)\[(?:TypeVar|~\w+)\]"), r"\1[T]"),
)

_TRACEBACK_HEADER = "Traceback (most recent call last):"
_CARETS = re.compile(r"\s*[\^~]+\s*")
_FRAME = re.compile(r'\s*File "(?P<file>[^"]*)"')


def _collapse_tracebacks(lines: list[str]) -> list[str]:
    """Reduce each traceback to what is stable across Python versions.

    The `Traceback` header and the final exception line stay, so a leak is still
    visible and the commit that fixes it still shows it disappearing. Frames
    from the user's own code -- pseudo-files such as `<code-block>` -- stay
    too, with their source line, because which line of their code failed is
    diagnostic content.

    Everything else inside a traceback goes: each run of frames from PDL, the
    standard library or a dependency becomes one `  ...` line. Those frames
    differ between the Python versions CI runs (3.11 to 3.15): how a call that
    spans lines is printed, the `~~~^^^` lines under it, the stdlib's own paths,
    and the depth at which a `RecursionError` fires. Frozen stdlib modules
    (`<frozen codecs>`) count as library frames. Caret lines go even under a
    user frame, for the same reason.
    """
    out: list[str] = []
    in_traceback = False
    keep_source = False
    for line in lines:
        if line.endswith(_TRACEBACK_HEADER):
            out.append(line)
            in_traceback, keep_source = True, False
            continue
        if in_traceback and line.startswith(" "):
            frame = _FRAME.match(line)
            if frame is not None:
                # `<code-block>` is a pseudo-file holding the user's code;
                # `<REPO>/src/...` is a real path that normalization has
                # already tokenized, and `<frozen codecs>` is the stdlib.
                name = frame.group("file")
                keep_source = (
                    name.startswith("<")
                    and "/" not in name
                    and not name.startswith("<frozen ")
                )
                if keep_source:
                    out.append(line)
                elif not out or out[-1] != "  ...":
                    out.append("  ...")
            elif _CARETS.fullmatch(line) or line.strip().startswith(
                "[Previous line repeated"
            ):
                continue
            elif keep_source:
                out.append(line)
            continue
        in_traceback = False
        out.append(line)
    return out


def normalize(text: str, workdir: Path) -> str:
    """Strip everything machine-, path- or clock-specific from captured output.

    Tracebacks are shortened but *not* removed (see `_collapse_tracebacks`). A
    traceback in a golden file is something the user sees, and it has to stay
    visible so that the diff in the commit that fixes it shows it disappearing.
    """
    if not text:
        return "(empty)\n"

    # Longest paths first so that nested prefixes do not shadow each other.
    replacements = [
        (str(workdir.resolve()), "<WORKDIR>"),
        (str(workdir), "<WORKDIR>"),
        (str(Path(sys.prefix).resolve()), "<VENV>"),
        (str(REPO_ROOT.resolve()), "<REPO>"),
    ]
    for path in sorted({p for p, _ in replacements}, key=len, reverse=True):
        token = next(t for p, t in replacements if p == path)
        text = text.replace(path, token)

    # site-packages and stdlib live under the tokens substituted above, but a
    # differently-rooted interpreter (system python, tox) needs its own pass.
    text = re.sub(r"/[^\s\"']*/site-packages", "<SITE>", text)
    text = re.sub(r"/usr/lib/python3\.\d+", "<PYLIB>", text)
    text = re.sub(r"python3\.\d+", "python3.X", text)

    for pattern, token in _SUBSTITUTIONS:
        text = pattern.sub(token, text)

    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    lines = _collapse_tracebacks(lines)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines) + "\n"


TRACEBACK_MARKERS = (
    "Traceback (most recent call last)",
    "During handling of the above exception",
    "The above exception was the direct cause",
)


def has_traceback(text: str) -> bool:
    """Whether a transcript exposes a Python traceback to the user."""
    return any(marker in text for marker in TRACEBACK_MARKERS)
