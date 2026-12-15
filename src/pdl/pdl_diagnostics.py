"""Structured diagnostics and their rendering.

A diagnostic is a small document, not a sentence: a location, a claim, the
evidence for the claim, and a next action. `Diagnostic` is that document as
data; `render` turns it into the text a user sees.

The rendering contract:

* Line 1 is ``<origin>:<line>:<col> - <message>``, once. ``:col`` is dropped when
  unknown, ``:line`` too, and the whole prefix is dropped when the diagnostic is
  *about* the origin rather than *inside* it (a missing file names its path in
  the message; a ``no_such_file.pdl - `` prefix would be noise).
* ``<origin>`` is the display token: ``prog.pdl`` for a program, the path for a
  ``-f`` data file, and the literal ``--data`` for a ``-d`` argument. Anything
  that is not a file cannot be mistaken for one.
* An optional ``  in <path>`` line carries the block/scope path, in the same
  form `pdl_location_utils.located_message` writes it.
* Excerpt lines are ``<lineno> | <source>``; annotation lines are ``  | `` plus
  spaces plus ``^`` plus an optional label. Non-adjacent lines are elided with
  ``...``. Tabs are rendered as a single space so caret arithmetic stays trivial,
  and a message about a tab therefore names it in words.
* The rule paragraph is indented two spaces with no prefix; ``  note:`` carries
  context and ``  help:`` the action, with continuations aligned under the text.
* No ANSI, no absolute paths, no severity token.

This module imports nothing from PDL, so it cannot participate in an import
cycle with the parser it serves.
"""

from __future__ import annotations

import difflib
import json
import re
import textwrap
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .pdl_context import PDLContext

WIDTH = 78
"""Wrap column for prose. Excerpt and suggestion *code* are never wrapped -- a
broken command line is worse than a long one."""

CLIP_MARK = "..."
"""Appended to a line the wrap could not break. See `wrap`."""

HEADER_MAX = 2 * WIDTH
"""Bound on one header or `  in <path>` line. Prose is wrapped by `wrap`, but a
header is one line by construction, and the text interpolated into it -- a
field name, a variable name, an expression -- comes from the user. Past this
the line is clipped and marked, like a prose line `wrap` could not break."""

EXCERPT_MAX = 75
"""Characters of source shown around a caret, matching PyYAML's own
``Mark.get_snippet``. A ``-d`` argument can be arbitrarily long and must not
become a wall of text."""

ORIGIN_PROGRAM = "program"
ORIGIN_ARGUMENT = "argument"
ORIGIN_DATA_FILE = "data-file"


@dataclass(frozen=True)
class Span:
    """One annotated point in the source. Lines and columns are 1-based."""

    line: int
    col: int | None = None
    label: str = ""
    primary: bool = False
    end_col: int | None = None
    """One past the last column of a range; the caret then spans it, `^^^`."""


@dataclass(frozen=True)
class Note:
    """``kind`` is ``"rule"`` for the paragraph, ``"note"`` for a ``note:`` line."""

    kind: str
    text: str


@dataclass(frozen=True)
class Suggestion:
    """``replacement`` is literal text the user can type; it is never wrapped."""

    text: str
    replacement: str = ""


@dataclass
class Diagnostic:  # pylint: disable=too-many-instance-attributes
    """One diagnostic, rendered once. A data container, so the field count is the point."""

    code: str
    """Identifier of the error class, e.g. ``E-CLI-001``: the same IDs the
    golden corpus in `tests/errors/corpus/` is keyed by. Carried, not rendered."""
    message: str
    file: str = ""
    spans: list[Span] = field(default_factory=list)
    block_path: list[str] | None = None
    notes: list[Note] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    source: str | None = None
    """The text the spans point into."""
    gutter: str = ""
    """Names the text `source` is when it is not the file: `output` for a
    block's output, `regex` for a pattern. Excerpt rows then read
    ``output:2 | ...``, so a line of a model's output is never shown as if it
    were line 2 of the `.pdl` file."""
    show_location: bool = True
    """False when the diagnostic is about the origin rather than inside it."""

    @property
    def text(self) -> str:
        return render(self)


def _primary(diag: Diagnostic) -> Span | None:
    for span in diag.spans:
        if span.primary:
            return span
    return diag.spans[0] if diag.spans else None


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def render(diag: Diagnostic) -> str:
    """Render a diagnostic as the text the user sees. No trailing newline."""
    lines: list[str] = [clip_line(_header(diag))]
    if diag.block_path:
        lines.append(clip_line("  in " + join_path(diag.block_path)))

    excerpt = _excerpt(diag)
    if excerpt:
        lines.append("")
        lines.extend(excerpt)

    for note in diag.notes:
        if note.kind == "rule":
            lines.append("")
            lines.extend(wrap(note.text, "  ", "  "))

    tail = [n for n in diag.notes if n.kind != "rule"]
    if tail or diag.suggestions:
        lines.append("")
        for note in tail:
            lines.extend(wrap(note.text, "  note: ", " " * 8))
        for suggestion in diag.suggestions:
            lines.extend(_suggestion_lines(suggestion))
    return "\n".join(lines)


def _header(diag: Diagnostic) -> str:
    if not diag.show_location or not diag.file:
        return diag.message
    prefix = diag.file
    primary = _primary(diag)
    if primary is not None:
        prefix += f":{primary.line}"
        if primary.col is not None:
            prefix += f":{primary.col}"
    return f"{prefix} - {diag.message}"


def join_path(path: Sequence[str]) -> str:
    """Spell a block path the way PDL writes it: `text[0].code`, `defs.f.return`."""
    out = ""
    for segment in path:
        if out and not segment.startswith("["):
            out += "."
        out += segment
    return out


def wrap(text: str, initial: str = "  ", subsequent: str = "  ") -> list[str]:
    """Wrap one paragraph into an indented body block, and clip it.

    Wrapping alone is not a bound. `break_long_words=False` keeps identifiers,
    paths and URLs intact, but it means a single unbreakable token comes back
    longer than `WIDTH`, and callers pass text that came from outside: a path,
    a variable name, a field name a user typed. The clip is what makes the
    width a bound.

    A clipped line is `WIDTH + len(CLIP_MARK)` characters, not `WIDTH`: the mark
    has to be visible past the column, or a truncated line reads as a complete
    one.
    """
    if not text:
        return []
    return [
        line if len(line) <= WIDTH else line[:WIDTH] + CLIP_MARK
        for line in textwrap.wrap(
            text,
            width=WIDTH,
            initial_indent=initial,
            subsequent_indent=subsequent,
            break_long_words=False,
            break_on_hyphens=False,
        )
    ]


def clip_line(text: str, limit: int = HEADER_MAX) -> str:
    """Clip one line to `limit` characters, marking the cut. See `HEADER_MAX`."""
    if len(text) <= limit:
        return text
    return text[:limit] + CLIP_MARK


def display_width(text: str) -> int:
    """Terminal columns `text` occupies, counting East Asian wide characters as two.

    A caret line is built from spaces, so it has to be padded by what the
    terminal draws, not by how many code points precede the column: a caret
    computed by code points sits one cell left for every CJK character before
    it, which is a confidently wrong location in the reader's own terminal.
    """
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def _suggestion_lines(suggestion: Suggestion) -> list[str]:
    single = suggestion.text
    if suggestion.replacement:
        single = f"{single} {suggestion.replacement}".strip()
    if len(single) + len("  help: ") <= WIDTH:
        return ["  help: " + single]
    lines = wrap(suggestion.text, "  help: ", " " * 8)
    if suggestion.replacement:
        lines.append(" " * 8 + suggestion.replacement)
    return lines


def _clip(line: str, col: int | None) -> tuple[str, int | None]:
    """Trim a long source line to a window around the caret, as PyYAML does."""
    if len(line) <= EXCERPT_MAX:
        return line, col
    anchor = (col or 1) - 1
    start = max(0, anchor - EXCERPT_MAX // 2)
    end = min(len(line), start + EXCERPT_MAX)
    start = max(0, end - EXCERPT_MAX)
    clipped = line[start:end]
    new_col = None if col is None else col - start
    if start > 0:
        clipped = " ... " + clipped
        if new_col is not None:
            new_col += 5
    if end < len(line):
        clipped = clipped + " ... "
    return clipped, new_col


def _clip_within(line: str, col: int | None, budget: int) -> tuple[str, int | None]:
    """`_clip`, with the ` ... ` markers counted against `budget`.

    A row prefixed `output:12 | ` has fewer columns to spend than one prefixed
    `3 | `, so the budget is the whole row minus its prefix. Separate from
    `_clip` so that no existing excerpt moves.
    """
    if len(line) <= budget:
        return line, col
    marker = " ... "
    room = max(budget - len(marker), 1)
    anchor = max((col or 1) - 1, 0)
    if anchor < room:
        return line[:room] + marker, col
    keep = max(budget - 2 * len(marker), 1)
    start = max(0, anchor - keep // 2)
    end = min(len(line), start + keep)
    start = max(0, end - keep)
    head = marker if start > 0 else ""
    tail = marker if end < len(line) else ""
    new_col = None if col is None else col - start + len(head)
    return head + line[start:end] + tail, new_col


def _fold_controls(line: str) -> str:
    """Every control character as one space.

    A gutter excerpt quotes a runtime value, and a model's output can hold an
    ANSI escape: nothing PDL prints may hand one to the terminal.
    """
    return "".join(
        " " if ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F else ch for ch in line
    )


def _excerpt(diag: Diagnostic) -> list[str]:
    """Source lines plus caret lines, in source order, at most two annotated."""
    if diag.source is None or not diag.spans:
        return []
    src = diag.source.split("\n")
    seen: set[tuple[int, int | None]] = set()
    spans: list[Span] = []
    for span in sorted(diag.spans, key=lambda s: (s.line, s.col or 0)):
        if not 1 <= span.line <= len(src):
            continue
        if (span.line, span.col) in seen:
            continue
        seen.add((span.line, span.col))
        spans.append(span)
    spans = spans[:2]
    if not spans:
        return []

    def _row(line: int) -> str:
        return f"{diag.gutter}:{line}" if diag.gutter else str(line)

    width = max(len(_row(s.line)) for s in spans)
    out: list[str] = []
    previous: int | None = None
    for span in spans:
        if previous is not None and span.line > previous + 1:
            out.append("...")
        if diag.gutter:
            text, col = _clip_within(
                _fold_controls(src[span.line - 1]), span.col, WIDTH - width - 3
            )
        else:
            text, col = _clip(src[span.line - 1].replace("\t", " "), span.col)
        out.append(f"{_row(span.line).rjust(width)} | {text}".rstrip())
        if col is not None and col >= 1:
            marks = 1
            if span.end_col is not None and span.col is not None:
                # The range moves with the clip, and stops at the clipped text.
                marks = max(min(span.end_col - span.col, len(text) - col + 1), 1)
            caret = (
                " " * width + " | " + " " * display_width(text[: col - 1]) + "^" * marks
            )
            if span.label:
                caret += " " + span.label
            out.append(caret.rstrip())
        previous = span.line
    return out


# --------------------------------------------------------------------------
# Reading a source file: E-CLI-001, E-CLI-002, E-CLI-006
# --------------------------------------------------------------------------

_PROGRAM_RULE = "`pdl` takes the path of a PDL program file."
_DATA_FILE_RULE = "`-f` takes the path of a YAML file of initial scope values."
_CHECK_PATH = "check the path, or run `pdl --help` for the expected arguments."
_CHECK_DATA_PATH = "check the path given to `-f`."


def _dir_listing(paths: Sequence[Path], limit: int = 3) -> str:
    """``\\`a.pdl\\`, \\`b.pdl\\`, and 4 more``. Always from a sorted sequence."""
    shown = ", ".join(f"`{p.name}`" for p in paths[:limit])
    if len(paths) > limit:
        shown += f", and {len(paths) - limit} more"
    return shown


def _pdl_files(directory: Path) -> list[Path]:
    try:
        return sorted(directory.glob("*.pdl"))
    except OSError:  # pragma: no cover - unreadable directory
        return []


def _near_miss(path: Path) -> str | None:
    """A sibling filename the user plausibly meant, or None.

    Two branches, cheapest first: a missing `.pdl` suffix, then a close spelling.
    `difflib` is stdlib and the candidate list comes from `sorted(iterdir())`, so
    the answer cannot vary between runs.
    """
    parent = path.parent
    if not path.suffix:
        candidate = parent / (path.name + ".pdl")
        if candidate.is_file():
            return str(candidate)
    try:
        names = sorted(p.name for p in parent.iterdir())
    except OSError:
        return None
    matches = difflib.get_close_matches(path.name, names, n=1, cutoff=0.7)
    if matches:
        return str(parent / matches[0])
    return None


def _directory_phrase(directory: Path) -> tuple[str, str]:
    """(lower-case, capitalised) ways to name a directory in prose."""
    if directory in (Path("."), Path("")):
        return "the current directory", "The directory"
    return f"`{directory}/`", f"The directory `{directory}/`"


def missing_file_diagnostic(path: Path, *, data_file: bool = False) -> Diagnostic:
    """E-CLI-001. The path itself is the subject, so it carries no location prefix."""
    display = str(path)
    parent = path.parent
    lower, capital = _directory_phrase(parent)

    suggestion = Suggestion(_CHECK_DATA_PATH if data_file else _CHECK_PATH)
    rule = _DATA_FILE_RULE if data_file else _PROGRAM_RULE

    guess = None if data_file else _near_miss(path)
    if guess is not None:
        evidence = "Nothing exists at that path."
        suggestion = Suggestion(f"did you mean `{guess}`?")
    elif not parent.exists():
        evidence = f"The directory `{parent}/` does not exist either."
    elif data_file:
        evidence = "Nothing exists at that path."
    else:
        siblings = _pdl_files(parent)
        if siblings:
            evidence = f"{capital} contains {_dir_listing(siblings)}."
        else:
            evidence = (
                f"Nothing exists at that path, and {lower} contains no `.pdl` files."
            )

    return Diagnostic(
        code="E-CLI-001",
        message=f"cannot read `{display}`: no such file",
        file=display,
        show_location=False,
        notes=[Note("rule", f"{rule} {evidence}")],
        suggestions=[suggestion],
    )


def directory_diagnostic(path: Path, *, data_file: bool = False) -> Diagnostic:
    """E-CLI-002. The next action is what is *inside* the directory, not a name."""
    display = str(path)
    inside = _pdl_files(path)
    if data_file:
        evidence = "A directory cannot be read as scope data."
        suggestion = Suggestion(_CHECK_DATA_PATH)
    elif len(inside) == 1:
        evidence = f"`{display}` contains one PDL program."
        suggestion = Suggestion(f"did you mean `pdl {inside[0]}`?")
    elif inside:
        evidence = f"`{display}` contains {_dir_listing(inside)}."
        suggestion = Suggestion(f"name one of them, e.g. `pdl {inside[0]}`.")
    else:
        evidence = f"`{display}` contains no `.pdl` files."
        # A placeholder, not a path inside `display`: the branch above already
        # established there is no program there, so naming one would be a
        # copy-pasteable command that cannot work.
        suggestion = Suggestion(
            "give the path of a program file, e.g. `pdl path/to/program.pdl`."
        )
    rule = (
        _DATA_FILE_RULE
        if data_file
        else "`pdl` takes the path of one PDL program file, usually with a `.pdl` suffix."
    )
    return Diagnostic(
        code="E-CLI-002",
        message=f"cannot read `{display}`: it is a directory, not a "
        + ("YAML data file" if data_file else "PDL program file"),
        file=display,
        show_location=False,
        notes=[Note("rule", f"{rule} {evidence}")],
        suggestions=[suggestion],
    )


def permission_diagnostic(path: Path, *, data_file: bool = False) -> Diagnostic:
    """E-CLI-006. Nothing about the file's contents is knowable."""
    display = str(path)
    rule = _DATA_FILE_RULE if data_file else _PROGRAM_RULE
    return Diagnostic(
        code="E-CLI-006",
        message=f"cannot read `{display}`: permission denied",
        file=display,
        show_location=False,
        notes=[Note("rule", f"{rule} The file exists, but this user cannot read it.")],
        suggestions=[
            Suggestion(f"check the file's permissions, e.g. `ls -l {display}`.")
        ],
    )


def source_read_diagnostic(
    path: Path, exc: OSError, *, data_file: bool = False
) -> Diagnostic:
    """Triage a failed `open`.

    Classification is on `Path.is_dir()` rather than on `errno`: Windows raises
    `PermissionError` for `open()` on a directory, and errno-only classification
    would send that user to the permissions branch.
    """
    if path.is_dir():
        return directory_diagnostic(path, data_file=data_file)
    if isinstance(exc, FileNotFoundError):
        return missing_file_diagnostic(path, data_file=data_file)
    return permission_diagnostic(path, data_file=data_file)


# --------------------------------------------------------------------------
# Decoding a source file: E-PARSE-005
# --------------------------------------------------------------------------

_UTF8_RULE = (
    "A PDL program must be UTF-8 encoded text. This file is not, so it cannot be "
    "read at all."
)
_UTF16_RULE = (
    "A PDL program must be UTF-8 encoded text. This file begins with a UTF-16 "
    "byte-order mark, so it cannot be read at all."
)
_UTF8_HELP = "re-save the file as UTF-8."
_REPLACEMENT_NOTE = (
    "each \N{REPLACEMENT CHARACTER} in the excerpt above stands for one byte "
    "that is not valid UTF-8; it is not a character in your file."
)

_UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")
"""The two UTF-16 byte-order marks. Both begin with a byte that cannot start a
UTF-8 character, so this branch is reached before anything else in the file
matters -- and it is the one encoding mistake common enough to earn its own
sentence."""


def _decode_headline(raw: bytes, start: int, end: int, reason: str) -> str:
    """Name the offending byte in PDL's words, not the codec's.

    ``reason`` comes from CPython's UTF-8 decoder and its values are a small
    closed set. The byte at ``start`` is the *first* byte of the malformed
    sequence, which is not the same as the byte the decoder choked on: for
    ``invalid continuation byte`` the caret belongs on the character that starts
    the sequence and the culprit is the byte at ``end``.
    """
    lead = raw[start] if start < len(raw) else None
    match reason:
        case "invalid start byte" if lead is not None:
            return f"byte 0x{lead:02x} cannot start a UTF-8 character"
        case "invalid continuation byte" if end < len(raw):
            return (
                f"byte 0x{raw[end]:02x} cannot continue the UTF-8 character "
                "that starts here"
            )
        case "unexpected end of data":
            return "the file ends in the middle of a UTF-8 character"
        case _:
            return f"byte 0x{lead:02x}: {reason}" if lead is not None else reason


def undecodable_diagnostic(
    display: str, raw: bytes | None, start: int | None, end: int, reason: str
) -> Diagnostic:
    """E-PARSE-005. The position is recomputed from the file's own bytes.

    ``UnicodeDecodeError.start`` is an offset into whatever the decoder was
    handed, which through a ``TextIOWrapper`` is not promised to be the whole
    file. The caller re-reads the file and re-decodes it in one piece, so that
    ``raw`` and ``start`` here are a file's bytes and an offset into them by
    construction. Both are ``None`` when the re-read did not reproduce the
    failure, in which case no position is claimed at all.

    The prefix is decoded with ``errors="replace"`` so that the column is exact
    rather than approximate: each undecodable byte becomes exactly one
    ``U+FFFD`` and every decodable character keeps its width, so the character
    columns of the excerpt and of the caret agree.
    """
    if raw is not None and raw[:2] in _UTF16_BOMS:
        return Diagnostic(
            code="E-PARSE-005",
            message=f"cannot read `{display}`: it is UTF-16, not UTF-8",
            file=display,
            show_location=False,
            notes=[Note("rule", _UTF16_RULE)],
            suggestions=[Suggestion(_UTF8_HELP)],
        )

    if raw is None or start is None:
        # The file was readable a moment ago and is not now, or its bytes have
        # changed. Everything below would be a guess, so none of it is said.
        return Diagnostic(
            code="E-PARSE-005",
            message=f"cannot read `{display}`: it is not valid UTF-8 ({reason})",
            file=display,
            show_location=False,
            notes=[Note("rule", _UTF8_RULE)],
            suggestions=[Suggestion(_UTF8_HELP)],
        )

    line_begin = raw.rfind(b"\n", 0, start) + 1
    line = raw.count(b"\n", 0, start) + 1
    col = len(raw[line_begin:start].decode("utf-8", "replace")) + 1
    return Diagnostic(
        code="E-PARSE-005",
        message=f"not valid UTF-8: {_decode_headline(raw, start, end, reason)}",
        file=display,
        spans=[Span(line=line, col=col, label="here", primary=True)],
        source=raw.decode("utf-8", "replace"),
        notes=[
            Note("rule", _UTF8_RULE),
            # Without this the excerpt is quietly dishonest: the reader has no
            # way to tell a `U+FFFD` this renderer substituted from one their
            # file really contains, and only the first bad byte is named in the
            # headline even when a run of them failed.
            Note("note", _REPLACEMENT_NOTE),
        ],
        suggestions=[Suggestion(_UTF8_HELP)],
    )


# --------------------------------------------------------------------------
# YAML: E-PARSE-001, E-PARSE-002, E-CLI-003
# --------------------------------------------------------------------------

_YAML_IS_PDL = (
    "A PDL program is a YAML document: it must parse as YAML before any PDL "
    "rule is checked."
)
_YAML_IS_DATA = "`--data` (`-d`) is read as a YAML mapping of variable names to values."
_YAML_IS_DATA_FILE = (
    "A `-f` data file is read as a YAML mapping of variable names to values."
)


@dataclass
class _Recognized:  # pylint: disable=too-many-instance-attributes
    """What one PyYAML `problem` string was recognized as."""

    headline: str
    primary_label: str = ""
    context_label: str = ""
    context_line: int | None = None
    context_col: int | None = None
    rule: str = ""
    help_text: str = ""
    help_replacement: str = ""


def _mask_escapes(line: str) -> str:
    return line.replace('\\"', "..").replace("\\'", "..")


def _unclosed_quote(
    lines: list[str], first: int, last: int
) -> tuple[int, int, str] | None:
    """The first line in ``[first, last]`` holding an unpaired quote.

    Quotes pair from the left, so when the count is odd the *last* occurrence is
    the one that opened the string nothing closes. Lines are 0-based here.

    This is the one heuristic in the YAML recognizers. When it does not fire the
    caller degrades to the generic branch rather than guessing.
    """
    for index in range(max(first, 0), min(last, len(lines) - 1) + 1):
        masked = _mask_escapes(lines[index])
        for quote, name in (('"', "double quote"), ("'", "single quote")):
            if masked.count(quote) % 2 == 1:
                return index, masked.rfind(quote), name
    return None


def _complete_flow_mapping(source: str) -> tuple[str, str] | None:
    """Turn ``{a: `` into ``{a: 1}``, or give up.

    Only fires when the input really does end at a key with no value, which is
    the shape that produces ``expected the node content``.
    """
    stripped = source.strip()
    if not stripped.endswith(":"):
        return None
    unclosed = stripped.count("{") - stripped.count("}")
    if unclosed > 0:
        return stripped + " 1" + "}" * unclosed, "close the brace"
    if unclosed == 0 and "{" not in stripped:
        return stripped + " 1", ""
    return None


def _recognize(  # pylint: disable=too-many-return-statements,too-many-arguments,too-many-positional-arguments
    problem: str,
    context: str | None,
    lines: list[str],
    context_line: int | None,
    problem_line: int,
    problem_col: int | None,
    origin: str,
    source: str,
) -> _Recognized:
    """Map PyYAML's `problem` string onto PDL's vocabulary.

    The set of `problem` strings is small and closed (`yaml/parser.py`,
    `yaml/scanner.py`), so this is a table rather than a parser. The fallback is
    deliberate: PyYAML's own text is preserved when there is nothing better, so
    an unrecognized failure still gets a file, a line, a column and a caret.
    """
    if problem.startswith("found character '\\t'"):
        prefix = lines[problem_line - 1][: (problem_col or 1) - 1] if lines else ""
        if prefix.strip() == "":
            return _Recognized(
                headline="tab character used for indentation",
                primary_label="tab character",
                rule="YAML allows only spaces for indentation.",
                help_text=f"replace the leading tab on line {problem_line} with spaces.",
            )
        return _Recognized(
            headline="a tab character cannot start a YAML value",
            primary_label="tab character",
            rule="YAML allows only spaces between tokens.",
            help_text=f"replace the tab on line {problem_line} with a space.",
        )

    if problem.startswith("expected <block end>, but found"):
        kind = "list" if "collection" in (context or "") else "mapping"
        found = _Recognized(
            headline=f"expected the end of the {kind}, but found another value",
            primary_label="so YAML read everything up to here as one value",
        )
        quote = _unclosed_quote(
            lines, (context_line or problem_line) - 1, problem_line - 1
        )
        if quote is not None:
            index, column, name = quote
            found.context_line = index + 1
            found.context_col = column + 1
            found.context_label = (
                f"this {name} opens a string that is never closed on this line"
            )
            # Only the close-the-string advice. An "or escape it as \\\"" clause
            # would be right inside an already-quoted string, but a reader
            # applying it to the line as it stands gets `- \"hello`, which YAML
            # accepts as a plain scalar beginning with a backslash: a parse
            # error traded for a silently wrong value.
            found.help_text = f"close the string on line {index + 1}"
            return found
        found.primary_label = "unexpected value"
        found.context_label = f"while parsing the {kind} that starts here"
        span = (
            f"lines {context_line}-{problem_line}"
            if context_line and context_line != problem_line
            else f"line {problem_line}"
        )
        found.help_text = f"check the indentation and the quoting of {span}."
        return found

    if problem == "found unexpected end of stream":
        return _Recognized(
            headline="a quoted string is never closed",
            primary_label="the input ends here, with the string still open",
            context_label="this quote is never closed",
            help_text=f"close the quote opened on line {context_line or problem_line}.",
        )

    if problem == "expected the node content, but found '<stream end>'":
        recognized = _Recognized(
            headline="expected a value, but the input ended",
            primary_label="a value is expected here",
        )
        completion = _complete_flow_mapping(source)
        if completion is not None:
            completed, brace = completion
            tail = " and close the brace" if brace else ""
            if origin == ORIGIN_ARGUMENT:
                recognized.help_text = f"give the key a value{tail}, e.g."
                recognized.help_replacement = f"-d '{completed}'"
            else:
                recognized.help_text = f"give the key a value{tail}, e.g. {completed}"
        else:
            recognized.help_text = f"complete the value on line {problem_line}."
        return recognized

    if problem.startswith("mapping values are not allowed here"):
        return _Recognized(
            headline="unexpected `:` in a value",
            primary_label="this `:` is read as a mapping key separator",
            help_text=f"quote the value on line {problem_line}.",
        )

    if problem.startswith("could not find expected ':'"):
        return _Recognized(
            headline="a mapping key has no `:`",
            primary_label="a `:` is expected before here",
            context_label="this key is never given a value",
            help_text=f"add `:` after the key on line {context_line or problem_line}.",
        )

    return _Recognized(
        headline=problem,
        help_text=f"check the syntax at line {problem_line}.",
    )


def _origin_rule(origin: str) -> str:
    if origin == ORIGIN_ARGUMENT:
        return _YAML_IS_DATA
    if origin == ORIGIN_DATA_FILE:
        return _YAML_IS_DATA_FILE
    return _YAML_IS_PDL


def _origin_note(origin: str, program: str | None) -> Note | None:
    """The sentence that says which of the user's two inputs is broken.

    The origin token in the header already cannot be read as a filename; this
    says it again in words, because either device alone is missable.
    """
    if origin == ORIGIN_ARGUMENT:
        named = f", not `{program}`; the program was never read" if program else ""
        return Note("note", f"this is the command-line argument{named}.")
    if origin == ORIGIN_DATA_FILE:
        return Note("note", "read as scope data because of `-f`.")
    return None


def yaml_diagnostic(  # pylint: disable=too-many-arguments
    exc: yaml.YAMLError,
    source: str,
    *,
    origin: str = ORIGIN_PROGRAM,
    file: str = "",
    program: str | None = None,
    code: str = "E-PARSE-001",
) -> Diagnostic:
    """Build a diagnostic from a PyYAML error over `source`.

    PyYAML already computes everything needed: `problem`, `context` and up to
    two `Mark`s carrying line and column. The excerpt comes from `source` rather
    than from `mark.buffer` so that the same code works whether or not the
    caller handed PyYAML a string.
    """
    lines = source.split("\n")
    origin_note = _origin_note(origin, program)
    if not isinstance(exc, yaml.MarkedYAMLError) or exc.problem_mark is None:
        # Chiefly `ReaderError`, which carries no marks at all.
        detail = str(getattr(exc, "problem", "") or exc).strip().replace("\n", " ")
        return Diagnostic(
            code=code,
            message=f"not valid YAML: {detail}",
            file=file,
            source=source,
            notes=[Note("rule", _origin_rule(origin))]
            + ([origin_note] if origin_note is not None else []),
        )

    problem_line = exc.problem_mark.line + 1
    problem_col = exc.problem_mark.column + 1
    context_line = exc.context_mark.line + 1 if exc.context_mark is not None else None
    context_col = exc.context_mark.column + 1 if exc.context_mark is not None else None

    recognized = _recognize(
        exc.problem or "",
        exc.context,
        lines,
        context_line,
        problem_line,
        problem_col,
        origin,
        source,
    )

    spans = [
        Span(
            line=problem_line,
            col=problem_col,
            label=recognized.primary_label,
            primary=True,
        )
    ]
    if context_line is not None and recognized.context_label:
        spans.append(
            Span(
                line=recognized.context_line or context_line,
                col=recognized.context_col or context_col,
                label=recognized.context_label,
            )
        )

    notes = [Note("rule", recognized.rule or _origin_rule(origin))]
    if origin_note is not None:
        notes.append(origin_note)

    suggestions = []
    if recognized.help_text:
        suggestions.append(
            Suggestion(recognized.help_text, recognized.help_replacement)
        )

    return Diagnostic(
        code=code,
        message=f"not valid YAML: {recognized.headline}",
        file=file,
        spans=spans,
        source=source,
        notes=notes,
        suggestions=suggestions,
    )


# --------------------------------------------------------------------------
# Duplicate mapping keys: E-PARSE-003
# --------------------------------------------------------------------------
#
# The one diagnostic in this module whose subject PyYAML did *not* object to.
# `text: a` twice is valid YAML by every reader's reckoning and builds a mapping
# holding `b`; the rule that it may not appear in a PDL program is PDL's own. So
# the message never says "not valid YAML" -- a reader who checked the same file
# with another YAML tool and was told it parses would be right.

_KEY_MAX = 40
"""How much of a repeated key is quoted. YAML allows a block scalar as a key, so
a key can be arbitrarily long and can contain newlines."""

_DUPLICATE_RULE = (
    "A YAML mapping gives each key one value. Most YAML readers accept a key "
    "written more than once and silently keep the last value, discarding the "
    "ones before it; PDL rejects the program instead of choosing between them "
    "for you."
)


def _key_label(key: str) -> str:
    """A repeated key as it may be quoted in prose: one line, bounded length."""
    folded = " ".join(key.split())
    if len(folded) > _KEY_MAX:
        return folded[: _KEY_MAX - 1] + "…"
    return folded


def _and_list(items: Sequence[str]) -> str:
    """`a`, `a` and `b`, `a`, `b` and `c` -- each backquoted."""
    quoted = [f"`{_key_label(i)}`" for i in items]
    if len(quoted) == 1:
        return quoted[0]
    return ", ".join(quoted[:-1]) + " and " + quoted[-1]


def duplicate_key_diagnostic(  # pylint: disable=too-many-arguments
    *,
    key: str,
    file: str,
    source: str,
    first_line: int,
    first_col: int,
    again_line: int,
    again_col: int,
    count: int = 2,
    block_path: Sequence[str] = (),
    siblings: Sequence[str] = (),
    other_mappings: int = 0,
) -> Diagnostic:
    """E-PARSE-003. A mapping key written more than once.

    The header is the *second* occurrence, the one that would have silently
    replaced the first, and the excerpt shows both, so the edit is in view.
    ``block_path`` is the path of the mapping; the `in` line names the
    repeated key inside it.

    Everything the caller passes is true of *one* mapping and one key. Where a
    program has more than one repeat, the surplus is reported as counts in
    ``note:`` lines rather than folded into the headline, so that the header,
    the excerpt and the ``help:`` all describe the same pair.
    """
    shown = _key_label(key)
    times = "twice" if count == 2 else f"{count} times"
    notes = [Note("rule", _DUPLICATE_RULE)]
    if count > 2:
        notes.append(
            Note(
                "note",
                f"`{shown}` is written {count} times here; the two shown above "
                "are the first two.",
            )
        )
    if siblings:
        verb = "is" if len(siblings) == 1 else "are"
        notes.append(
            Note(
                "note",
                f"{_and_list(siblings)} {verb} also written more than once in "
                "this mapping.",
            )
        )
    if other_mappings:
        plural = "" if other_mappings == 1 else "s"
        verb = "has" if other_mappings == 1 else "have"
        notes.append(
            Note(
                "note",
                f"{other_mappings} other mapping{plural} in this program "
                f"{verb} a repeated key too.",
            )
        )
    action = "remove one of them" if count == 2 else "remove all but one"
    return Diagnostic(
        code="E-PARSE-003",
        message=f"the key `{shown}` is written {times} in the same mapping",
        file=file,
        spans=[
            Span(line=first_line, col=first_col, label="first written here"),
            Span(
                line=again_line,
                col=again_col,
                label="written again here",
                primary=True,
            ),
        ],
        # The key is quoted as `shown`, so a block-scalar key stays one line.
        block_path=[*block_path, shown],
        source=source,
        notes=notes,
        suggestions=[Suggestion(f"{action}, or merge them into a single `{shown}:`.")],
    )


# --------------------------------------------------------------------------
# Reading an included or imported program: E-RUNTIME-001, E-RUNTIME-002
# --------------------------------------------------------------------------
#
# These are *inside* a program: the location is the `include:` or `import:`
# block, which the runtime error path renders as the header, and the file that
# could not be read lives in the message. So the diagnostics below carry no
# location of their own.


def _as_written(written: str, candidate: Path, keyword: str) -> str:
    """Name ``candidate`` the way the user writes this block's path.

    `import:` appends `.pdl` to a path that does not end in it, so both forms
    resolve and the user's own choice is kept: the suggestion is then a minimal
    edit rather than a style correction. `include:` takes the path as written.
    """
    text = str(candidate)
    if keyword == "import" and not written.endswith(".pdl") and text.endswith(".pdl"):
        return text[: -len(".pdl")]
    return text


def _program_candidates(search_dir: Path, importing: Path | None) -> list[Path]:
    """The `.pdl` files in ``search_dir`` the block could plausibly name.

    The file holding the block is dropped. It is always in the list when the
    path points at its own directory, and naming yourself is a cycle, never the
    intended fix.
    """
    candidates = _pdl_files(search_dir)
    if importing is None:
        return candidates
    try:
        own = importing.resolve()
        return [p for p in candidates if p.resolve() != own]
    except OSError:  # pragma: no cover - unresolvable path
        return candidates


def _read_rule(written: str, display: str, cwd: Path, keyword: str) -> str:
    """Why the file PDL opened is not the string the user typed.

    Two independent reasons, either, both or neither: the appended ``.pdl``
    suffix and the directory PDL resolves from. Only the ones that apply are
    named.
    """
    from_cwd = cwd not in (Path("."), Path(""))
    if keyword == "import" and not written.endswith(".pdl"):
        rule = (
            f"`import: {written}` looks for the file `{display}`: PDL appends "
            "`.pdl` to an import path that does not already end in it."
        )
        if from_cwd:
            rule += f" It is resolved from `{cwd}/`."
        return rule
    if from_cwd:
        return f"`{keyword}: {written}` is resolved from `{cwd}/`."
    return f"`{keyword}:` reads a PDL program from the file it names."


def _beside(importing: Path | None, resolved: Path, cwd: Path) -> Path | None:
    """The file the path names if read from the directory of the file holding it.

    None unless that directory differs from the one PDL resolves from and the
    file exists there. An absolute path resolves the same from anywhere.
    """
    if importing is None or importing.parent == cwd:
        return None
    try:
        relative = resolved.relative_to(cwd)
    except ValueError:
        return None
    sibling = importing.parent / relative
    return sibling if sibling.is_file() else None


def _missing_program(  # pylint: disable=too-many-locals,too-many-return-statements
    written: str,
    resolved: Path,
    cwd: Path,
    importing: Path | None,
    keyword: str,
) -> tuple[str, str, Suggestion]:
    """Headline, evidence and next action for an `include:`/`import:` that found nothing.

    Branches are checked in order and the first match wins. The directory
    searched is ``resolved.parent``, the one PDL actually opened in, so nothing
    here can claim to have looked somewhere PDL did not.
    """
    display = str(resolved)
    headline = f"cannot {keyword} `{written}`: no such file"
    if display != written:
        headline += f" `{display}`"

    search_dir = resolved.parent
    lower, capital = _directory_phrase(search_dir)
    cwd_lower, _ = _directory_phrase(cwd)
    base_help = Suggestion(f"check the path; it is resolved relative to {cwd_lower}.")

    # 1. The suffix trap: the file the user named is right there, and `import:`
    #    cannot read it. Phrased conditionally, because a rename followed
    #    blindly turns this error into a schema error when the file is data.
    unsuffixed = cwd / written
    if keyword == "import" and not written.endswith(".pdl") and unsuffixed.is_file():
        evidence = (
            f"`{unsuffixed}` exists, but `import:` reads only files whose names "
            "end in `.pdl`."
        )
        renamed = Path(written).with_suffix(".pdl")
        if Path(written).suffix:
            action = (
                f"if `{unsuffixed}` is a PDL program, rename it to `{renamed}` "
                f"and write `import: {Path(written).with_suffix('')}`."
            )
        else:
            action = f"if `{unsuffixed}` is a PDL program, rename it to `{renamed}`."
        return headline, evidence, Suggestion(action)

    # 2. The path is right relative to the file holding the block, which is not
    #    where PDL resolves it from. The fix is the same file, spelled from the
    #    directory PDL does resolve from.
    sibling = _beside(importing, resolved, cwd)
    if sibling is not None:
        try:
            respelled = sibling.relative_to(cwd)
        except ValueError:
            respelled = sibling
        return (
            headline,
            f"`{sibling}` exists, next to the file that contains this "
            f"`{keyword}:`.",
            Suggestion(
                f"did you mean `{keyword}: "
                f"{_as_written(written, respelled, keyword)}`?"
            ),
        )

    candidates = _program_candidates(search_dir, importing)

    # A block inside an included or imported file whose path resolves back to
    # the top-level program's directory. The top-level program sits there and is
    # not the file holding the block, so `_program_candidates` keeps it -- and
    # naming it from a file it included is a cycle. The suggestions below are
    # withheld in that shape; the facts are still stated.
    would_cycle = importing is not None and search_dir == cwd != importing.parent

    # 3. A near miss, matched on what the user *wrote* rather than on the
    #    suffixed form: scoring `nosuch.pdl` against `helper.pdl` would credit
    #    every candidate with the four characters PDL itself added.
    names = [p.stem for p in candidates]
    matches = difflib.get_close_matches(Path(written).stem, names, n=1, cutoff=0.7)
    if matches and not would_cycle:
        best = candidates[names.index(matches[0])]
        respelled = Path(written).parent / best.name
        return (
            headline,
            "Nothing exists at that path.",
            Suggestion(
                f"did you mean `{keyword}: "
                f"{_as_written(written, respelled, keyword)}`?"
            ),
        )

    if not search_dir.exists():
        return headline, f"{capital} does not exist.", base_help

    if candidates:
        listing = f"{capital} contains {_dir_listing(candidates)}."
        if would_cycle:
            return headline, listing, base_help
        respelled = Path(written).parent / candidates[0].name
        return (
            headline,
            listing,
            Suggestion(
                f"name one of them, e.g. `{keyword}: "
                f"{_as_written(written, respelled, keyword)}`."
            ),
        )

    return (
        headline,
        f"Nothing exists at that path, and {lower} contains no other `.pdl` files.",
        base_help,
    )


def program_read_diagnostic(  # pylint: disable=too-many-arguments
    *,
    keyword: str,
    written: str,
    resolved: Path,
    cwd: Path,
    exc: OSError,
    importing: Path | None = None,
) -> Diagnostic:
    """E-RUNTIME-001 (`include:`), E-RUNTIME-002 (`import:`): the file named cannot be read.

    ``written`` is what the user typed and ``resolved`` is what PDL opened; the
    two differ whenever PDL appended `.pdl` or prefixed the directory paths are
    resolved from, ``cwd``. ``importing`` is the file holding the block, or
    None when the program is not a file.

    Classification is on ``resolved.is_dir()`` rather than on the exception, for
    the same reason as `source_read_diagnostic`: Windows raises
    `PermissionError` for `open()` on a directory.
    """
    display = str(resolved)
    cwd_lower, _ = _directory_phrase(cwd)

    if resolved.is_dir():
        if display == written:
            headline = f"cannot {keyword} `{written}`: it is a directory, not a file"
        else:
            headline = (
                f"cannot {keyword} `{written}`: `{display}` is a directory, not a file"
            )
        evidence = f"A directory cannot be {keyword}d."
        inside = _pdl_files(resolved)
        if inside:
            suggestion = Suggestion(
                "name a program inside it, e.g. "
                f"`{keyword}: {_as_written(written, Path(written) / inside[0].name, keyword)}`."
            )
        else:
            suggestion = Suggestion("give the path of a PDL program file.")
    elif isinstance(exc, FileNotFoundError):
        headline, evidence, suggestion = _missing_program(
            written, resolved, cwd, importing, keyword
        )
    elif isinstance(exc, PermissionError):
        headline = (
            f"cannot {keyword} `{written}`: permission denied reading `{display}`"
        )
        evidence = "The file exists, but this user cannot read it."
        suggestion = Suggestion(
            f"check the file's permissions, e.g. `ls -l {display}`."
        )
    else:
        detail = exc.strerror or str(exc)
        headline = f"cannot {keyword} `{written}`: cannot read `{display}` ({detail})"
        evidence = "The file could not be opened."
        suggestion = Suggestion(
            f"check the path; it is resolved relative to {cwd_lower}."
        )

    notes = [Note("rule", f"{_read_rule(written, display, cwd, keyword)} {evidence}")]
    # Said only where the distinction bites: paths are resolved from one
    # directory for the whole run, so a block inside a file elsewhere does not
    # resolve from that file's directory.
    if importing is not None and importing.parent != cwd:
        notes.append(
            Note(
                "note",
                f"`{keyword}:` paths are resolved from {cwd_lower}, not from the "
                f"directory of the file that contains this `{keyword}:`.",
            )
        )

    return Diagnostic(
        code="E-RUNTIME-001" if keyword == "include" else "E-RUNTIME-002",
        message=headline,
        show_location=False,
        notes=notes,
        suggestions=[suggestion],
    )


# --------------------------------------------------------------------------
# Scope validation: E-CLI-004
# --------------------------------------------------------------------------

_DEFAULTS_KEY = "pdl_model_default_parameters"
_DEFAULTS_RULE = "Each entry maps a model-name pattern to a table of parameters."
_DEFAULTS_ADVICE = {
    "not-a-list": "give a list of entries, e.g.",
    "entry-not-a-mapping": "make each entry a mapping of pattern to parameters, e.g.",
    "value-not-a-table": "wrap the parameters in a table, e.g.",
}


def _yaml_scalar(value: Any) -> str:
    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)


def _defaults_example(pattern: Any, value: Any, origin: str, reason: str) -> str:
    """The shape the user meant, written the way the origin would write it.

    `temperature` is an illustration: the parameter name the user intended is
    exactly what is missing, so it cannot be recovered. The offending value is
    reused only when it really was meant to be a parameter value, so the example
    reads as the user's own edit rather than as a value plucked from elsewhere.
    """
    if reason == "value-not-a-table" and isinstance(value, (bool, int, float, str)):
        parameter = _yaml_scalar(value)
    else:
        parameter = "0.7"
    key = _yaml_scalar(pattern) if isinstance(pattern, str) else '"*"'
    table = "[{" + key + ": {temperature: " + parameter + "}}]"
    if origin == ORIGIN_ARGUMENT:
        return "-d '{" + _DEFAULTS_KEY + ": " + table + "}'"
    return _DEFAULTS_KEY + ": " + table


def model_defaults_diagnostic(  # pylint: disable=too-many-arguments
    *,
    path: Sequence[str],
    pattern: Any,
    value: Any,
    reason: str,
    origin: str,
    origin_file: str,
    program: str | None,
) -> Diagnostic:
    """E-CLI-004: `pdl_model_default_parameters` has the wrong shape.

    `origin` is not guessed: the CLI merges the built-in defaults, then `-f`,
    then `-d`, so a membership test on each dict as it is merged names the
    source exactly.
    """
    match reason:
        case "not-a-list":
            evidence = (
                f"`{_DEFAULTS_KEY}` is a list of entries. "
                f"Here it is `{_yaml_scalar(value)}`, which is not a list."
            )
        case "entry-not-a-mapping":
            evidence = (
                f"{_DEFAULTS_RULE} Here the entry is `{_yaml_scalar(value)}`, "
                "which is not a mapping."
            )
        case _:
            evidence = (
                f"{_DEFAULTS_RULE} Here the pattern `{pattern}` is mapped to "
                f"`{_yaml_scalar(value)}`, which is not a table."
            )

    notes = [Note("rule", evidence)]
    named = f", not from `{program}`" if program else ""
    if origin == ORIGIN_ARGUMENT:
        notes.append(
            Note(
                "note",
                f"this value comes from the `--data` command-line argument{named}.",
            )
        )
    elif origin == ORIGIN_DATA_FILE:
        notes.append(
            Note(
                "note",
                f"this value comes from the data file `{origin_file}` given with "
                f"`-f`{named}.",
            )
        )
    else:
        notes.append(
            Note(
                "note",
                "this value comes from PDL's built-in model defaults, which is a "
                "bug in PDL itself rather than in anything you wrote.",
            )
        )

    return Diagnostic(
        code="E-CLI-004",
        message=f"malformed `{_DEFAULTS_KEY}`",
        file=origin_file,
        show_location=bool(origin_file),
        block_path=list(path),
        notes=notes,
        suggestions=[
            Suggestion(
                _DEFAULTS_ADVICE.get(reason, _DEFAULTS_ADVICE["value-not-a-table"]),
                _defaults_example(pattern, value, origin, reason),
            )
        ],
    )


# --------------------------------------------------------------------------
# Schema unions: E-SCHEMA-001/002 near misses, E-SCHEMA-005, -006, -007, -008
#
# `pdl_schema_error_analyzer` decides *which* branch of a union a mapping was
# meant as; these builders say what is wrong with it once it has. They take
# PDL's vocabulary -- the block-selecting fields, the fields every block
# shares -- as arguments, because this module imports nothing from PDL.
# --------------------------------------------------------------------------

_NEAR_MISS_CUTOFF = 0.7
"""`difflib` cutoff, the same one `_near_miss` and `_missing_program` use."""

_VALUE_MAX = 40
"""Longest value a suggestion quotes inline. A suggestion the user is meant to
type has to fit on the line it is printed on."""

_FIELD_OF_KINDS = "`{name}` is a field of {kinds} blocks."

_MISSING_FIELD = "Missing required field: {field}"

_MISSING_KIND = "Missing the field that names the kind of block"

_DID_YOU_MEAN = "did you mean `{meant}:` instead of `{written}:`?"
"""The one spelling of a near-miss field correction, shared by
`no_block_kind_diagnostics` and `field_not_allowed_diagnostic`."""

_FIELD_NOT_ALLOWED = "Field not allowed: {field}"

_CONTRIBUTE_RULE = (
    "A `contribute` entry is either `result` or `context`, written as a bare list "
    "item, or a mapping with a single key naming where to contribute."
)


def _oxford(names: Sequence[Any], conjunction: str = "or") -> str:
    """``\\`a\\`, \\`b\\` or \\`c\\```, from an ordered sequence and never a set.

    The list is part of a diagnostic, so its order has to be a property of the
    program rather than of `PYTHONHASHSEED`.
    """
    quoted = [f"`{name}`" for name in names]
    if not quoted:
        return ""
    if len(quoted) == 1:
        return quoted[0]
    return ", ".join(quoted[:-1]) + f" {conjunction} " + quoted[-1]


def _flow_value(value: Any) -> str:
    """A value as one line of YAML flow style, or `""` if it is too long to show."""
    try:
        dumped = yaml.safe_dump(
            value, default_flow_style=True, width=10**6, sort_keys=False
        ).strip()
    except yaml.YAMLError:
        return ""
    if dumped.endswith("\n..."):
        dumped = dumped[: -len("\n...")]
    if "\n" in dumped or len(dumped) > _VALUE_MAX:
        return ""
    return dumped


def _scalar_text(value: Any) -> str:
    """A scalar as the user wrote it, without JSON's quotes around a string."""
    if isinstance(value, str):
        return value
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return _yaml_scalar(value)


def no_block_kind_diagnostics(  # pylint: disable=too-many-arguments
    *,
    value: Mapping[str, Any],
    unrecognised: Sequence[str],
    near_miss_pool: Sequence[str],
    known_fields: Mapping[str, Sequence[str]],
    kind_fields: Mapping[str, str],
    in_list: bool,
) -> list[tuple[str | None, Diagnostic]]:
    """E-SCHEMA-007. A mapping whose keys name no kind of block.

    Reported in the words used for any other block, and only about what is
    actually wrong. A key no block takes is `Field not allowed:`, with a near
    miss when there is one (`modle:`). A key some block does take (`input:`) is
    not wrong in itself, so it gets no message of its own; what it shows is
    which kind of block was meant, and when nothing else names that kind, the
    mapping is reported as `Missing required field:` for the field that would.
    When no key looks like part of a block at all, the mapping was probably
    meant as a value, and the first key's message offers the `data:` rewrite.

    `known_fields` maps every field some block accepts to the kinds that accept
    it, and `kind_fields` maps a kind to the field that selects it. Returns
    `(key, diagnostic)` pairs for the caller to locate, the key `None` for a
    diagnostic about the whole mapping.
    """
    unknown = [key for key in unrecognised if not known_fields.get(key)]
    known = [key for key in unrecognised if known_fields.get(key)]

    extras: list[tuple[str | None, Diagnostic]] = []
    names_a_kind = False
    for key in unknown:
        close = difflib.get_close_matches(
            key, list(near_miss_pool), n=1, cutoff=_NEAR_MISS_CUTOFF
        )
        suggestions = []
        if close:
            names_a_kind = names_a_kind or close[0] in kind_fields.values()
            suggestions.append(
                Suggestion(_DID_YOU_MEAN.format(meant=close[0], written=key))
            )
        extras.append(
            (
                key,
                Diagnostic(
                    code="E-SCHEMA-007",
                    message=_FIELD_NOT_ALLOWED.format(field=key),
                    suggestions=suggestions,
                ),
            )
        )

    out: list[tuple[str | None, Diagnostic]] = []
    if known and not names_a_kind:
        out.append((None, _missing_kind_diagnostic(known, known_fields, kind_fields)))
    out += extras
    if not known and not any(d.suggestions for _, d in extras):
        extras[0][1].suggestions.append(_data_block_suggestion(value, in_list))
    return out


def _missing_kind_diagnostic(
    known: Sequence[str],
    known_fields: Mapping[str, Sequence[str]],
    kind_fields: Mapping[str, str],
) -> Diagnostic:
    """The field that would name the block its other keys belong to."""
    kinds = list(known_fields[known[0]])
    for key in known[1:]:
        kinds = [kind for kind in kinds if kind in known_fields[key]]
    if not kinds:
        # The keys belong to different kinds of block; name them all.
        kinds = []
        for key in known:
            kinds += [kind for kind in known_fields[key] if kind not in kinds]
    fields = [kind_fields[kind] for kind in kinds if kind in kind_fields]
    if fields and len(fields) <= 3:
        listed = fields[0] if len(fields) == 1 else ", ".join(fields[:-1])
        if len(fields) > 1:
            listed += " or " + fields[-1]
        message = _MISSING_FIELD.format(field=listed)
    else:
        message = _MISSING_KIND
    notes = []
    for key in known:
        kinds_of_key = known_fields[key]
        named = "several kinds of" if len(kinds_of_key) > 3 else _oxford(kinds_of_key)
        notes.append(Note("note", _FIELD_OF_KINDS.format(name=key, kinds=named)))
    return Diagnostic(code="E-SCHEMA-007", message=message, notes=notes)


def _data_block_suggestion(value: Any, in_list: bool) -> Suggestion:
    """The edit that turns a mapping the user meant as a value into a block.

    `data:` is the block whose job is to be a value, so this is the one
    rewriting that cannot change what the program means. Dropping the `- `
    instead -- making the mapping a field of the enclosing block -- would turn a
    list item into a YAML error.
    """
    flow = _flow_value(value)
    subject = "item" if in_list else "block"
    if not flow:
        return Suggestion(
            f"if this {subject} is meant to produce a value rather than run a "
            "block, put it under a `data:` key."
        )
    return Suggestion(
        f"if this {subject} is meant to produce the value `{flow}`, write it as",
        replacement=("- " if in_list else "") + f"data: {flow}",
    )


def field_not_allowed_diagnostic(
    *, written: str, candidates: Sequence[str]
) -> Diagnostic:
    """E-SCHEMA-001 and E-SCHEMA-002: a key the mapping it is written in does not take.

    The message is unchanged; the addition is the `help:` line for a near miss.
    `candidates` is the field names the correction may be drawn from, in a
    stable order -- `difflib` breaks ties by position. The caller supplies it
    already filtered, and an empty sequence means "do not guess": only the
    analyzer knows whether the schema it checked is the one the user meant.
    """
    close = difflib.get_close_matches(
        written, list(candidates), n=1, cutoff=_NEAR_MISS_CUTOFF
    )
    return Diagnostic(
        code="E-SCHEMA-001",
        message=_FIELD_NOT_ALLOWED.format(field=written),
        suggestions=(
            [Suggestion(_DID_YOU_MEAN.format(meant=close[0], written=written))]
            if close
            else []
        ),
    )


def unknown_tag_diagnostic(
    *,
    written: Any,
    key: str,
    headline: str,
    rule: str,
    known: Sequence[str],
) -> Diagnostic:
    """E-SCHEMA-006. A discriminator whose value names no branch of its union.

    `kind: totally-made-up`, `lang: ruby`, `platform: bedrock`. The only
    suggestion is a near miss: there is no right answer to `lang: ruby`, and
    "use one of the languages above" would restate the rule one line down.
    """
    shown = _scalar_text(written)
    close = difflib.get_close_matches(shown, list(known), n=1, cutoff=_NEAR_MISS_CUTOFF)
    return Diagnostic(
        code="E-SCHEMA-006",
        message=headline.format(value=shown, key=key),
        notes=[Note("rule", rule.format(names=_oxford(known, "and"), key=key))],
        suggestions=(
            [Suggestion(f"did you mean `{key}: {close[0]}`?")] if close else []
        ),
    )


def scalar_value_diagnostic(
    *,
    value: Any,
    field_name: str | None,
    accepted: Sequence[Any],
    mapping_keys: Sequence[str] = (),
) -> Diagnostic:
    """E-SCHEMA-005. A scalar that is not one of the values its field accepts.

    The rule lists what is accepted; the only `help:` is a near miss, since
    "use one of these" would repeat the rule.
    """
    if field_name:
        message = f"`{_scalar_text(value)}` is not a valid value for `{field_name}:`"
        rule = f"`{field_name}:` accepts {_oxford(accepted)}"
    else:
        message = f"`{_scalar_text(value)}` is not a valid value here"
        rule = f"This field accepts {_oxford(accepted)}"
    if mapping_keys:
        # `regex:` with the colon: it is a key, and a bare `regex` reads as a value.
        rule += f", or a mapping with a {_oxford([k + ':' for k in mapping_keys])} key"
    rule += "."

    close = difflib.get_close_matches(
        _scalar_text(value),
        [_scalar_text(a) for a in accepted],
        n=1,
        cutoff=_NEAR_MISS_CUTOFF,
    )
    suggestions = []
    if close and field_name:
        suggestions.append(Suggestion(f"did you mean `{field_name}: {close[0]}`?"))
    elif close:
        suggestions.append(Suggestion(f"did you mean `{close[0]}`?"))

    return Diagnostic(
        code="E-SCHEMA-005",
        message=message,
        notes=[Note("rule", rule)],
        suggestions=suggestions,
    )


def bare_contribute_target_diagnostic(keys: Sequence[str]) -> Diagnostic:
    """E-SCHEMA-008. `contribute: [{result: 1}]`: a bare target written as a key.

    Reporting the mapping's value instead ("`result:` should be a mapping")
    sends the reader the wrong way; the key is the thing to say.
    """
    named = _oxford(keys, "and")
    items = " then ".join(f"`- {k}`" for k in keys)
    plural = len(keys) > 1
    return Diagnostic(
        code="E-SCHEMA-008",
        message=f"{named} {'are' if plural else 'is'} written as "
        f"{'mapping keys' if plural else 'a mapping key'}, but "
        f"{'they take' if plural else 'it takes'} no value",
        notes=[Note("rule", _CONTRIBUTE_RULE)],
        suggestions=[
            Suggestion(
                f"write {items} as {'items' if plural else 'an item'} of the list."
            )
        ],
    )


# --------------------------------------------------------------------------
# Shapes and types: E-SCHEMA-004, E-SCHEMA-006, E-SCHEMA-009
#
# A value of the wrong type or shape, said in PDL's words rather than Python's
# (`42 should be of type <class 'str'>`) or JSON Schema's (`should be of type
# {'anyOf': [...]}`). The value is quoted as the user wrote it, in YAML, not
# as a Python repr. A `help:` is offered only when it is a rewrite of the
# user's own value that the analyzer has checked against the schema.
# --------------------------------------------------------------------------

_YAML_SHAPES: tuple[tuple[type | tuple[type, ...], str], ...] = (
    # `bool` before `int`, because it is a subclass of it.
    (bool, "boolean"),
    (int, "integer"),
    (float, "number"),
    (str, "string"),
    ((list, tuple), "list"),
    (dict, "mapping"),
)
"""YAML's shapes in the words PDL's documentation uses for them."""


def _yaml_shape(value: Any) -> str:
    if value is None:
        return "null"
    for kinds, name in _YAML_SHAPES:
        if isinstance(value, kinds):
            return name
    return "value"


def _with_article(word: str) -> str:
    return ("an " if word[:1] in "aeiou" else "a ") + word


def yaml_value(value: Any) -> str:
    """The value as YAML on one line, or `""` when it is too long to show."""
    if isinstance(value, (dict, list, tuple)):
        return _flow_value(value)
    text = _scalar_text(value)
    return text if text and len(text) <= _VALUE_MAX and "\n" not in text else ""


def _subject(field_name: str | None, subject: str) -> str:
    """What the claim is about.

    The field name comes from the location the analyzer is walking, which is
    right for PDL's own schema. It is not right when a value the program
    *produced* is checked against a type it declared: the location then ends in
    `spec`, and "`spec:` should be a list" would blame the declaration for the
    result. Those callers pass `subject`, and it wins.
    """
    if subject:
        return subject
    if field_name:
        return f"`{field_name}:`"
    return "this value"


def _found(value: Any) -> str:
    """`` `result` is a string ``, or the shape alone when the value is too big."""
    shown = yaml_value(value)
    shape = _with_article(_yaml_shape(value))
    return f"`{shown}` is {shape}" if shown else f"it is {shape}"


def _rewrite(text: str, field_name: str | None, rewritten: str) -> list[Suggestion]:
    if not rewritten or not field_name:
        return []
    return [Suggestion(text, f"{field_name}: {rewritten}")]


def wrong_type_diagnostic(
    *,
    field_name: str | None,
    subject: str = "",
    value: Any,
    expected: Sequence[str],
    key_names: Sequence[str] = (),
) -> Diagnostic:
    """E-SCHEMA-004. A value of a type the field does not take.

    `expected` is the shapes the field takes, in PDL's words. `key_names` are
    the keys of its mapping form, when it has one with fixed keys: the one
    piece of the schema a reader can act on.
    """
    subj = _subject(field_name, subject)
    words = [_with_article(word) for word in expected]
    if len(words) > 1:
        listed = ", ".join(words[:-1]) + " or " + words[-1]
    else:
        listed = "".join(words)
    if listed:
        message = f"{subj} should be {listed}, but {_found(value)}"
    else:
        message = f"{subj} has a value PDL does not accept: {_found(value)}"
    notes = []
    if key_names and "mapping" in expected:
        notes.append(
            Note("rule", f"As a mapping, {subj} takes the keys {_oxford(key_names)}.")
        )
    return Diagnostic(code="E-SCHEMA-004", message=message, notes=notes)


def list_expected_diagnostic(
    *, field_name: str | None, subject: str = "", value: Any, wrapped: str = ""
) -> Diagnostic:
    """E-SCHEMA-009. A value where a list of them is wanted: `contribute: result`.

    `wrapped` is the user's value in a one-element list, already checked.
    """
    subj = _subject(field_name, subject)
    return Diagnostic(
        code="E-SCHEMA-009",
        message=f"{subj} should be a list, but {_found(value)}",
        suggestions=_rewrite("put the value in a list:", field_name, wrapped),
    )


def mapping_expected_diagnostic(
    *, field_name: str | None, subject: str = "", value: Any, merged: str = ""
) -> Diagnostic:
    """E-SCHEMA-009. A list or a scalar where a mapping is wanted: `defs:` as a list.

    `merged` is the user's list of single-entry mappings folded into one
    mapping, already checked. No key and no value is invented.
    """
    subj = _subject(field_name, subject)
    return Diagnostic(
        code="E-SCHEMA-009",
        message=f"{subj} should be a mapping, but {_found(value)}",
        suggestions=_rewrite("write the entries as one mapping:", field_name, merged),
    )


def single_value_diagnostic(  # pylint: disable=too-many-arguments
    *,
    field_name: str | None,
    subject: str = "",
    value: Any,
    takes_a_block: bool = False,
    only: str = "",
    in_order: str = "",
) -> Diagnostic:
    """E-SCHEMA-009. A list in a field that takes one value: `fallback:` as a list.

    `only` is the list's single element, and `in_order` the `text:` block that
    runs several in sequence; both already checked.
    """
    subj = _subject(field_name, subject)
    expected = "one block" if takes_a_block else "a single value"
    if only:
        what = "block" if takes_a_block else "value"
        suggestions = _rewrite(f"write the one {what} on its own:", field_name, only)
    else:
        suggestions = _rewrite(
            "run them in order from one block:", field_name, in_order
        )
    return Diagnostic(
        code="E-SCHEMA-009",
        message=f"{subj} should be {expected}, but {_found(value)}",
        suggestions=suggestions,
    )


def list_length_diagnostic(  # pylint: disable=too-many-arguments
    *,
    field_name: str | None,
    subject: str = "",
    count: int,
    minimum: int | None,
    maximum: int | None,
    kept: str = "",
) -> Diagnostic:
    """E-SCHEMA-009. A list whose length the schema fixes: `jitter: [1, 2, 3]`.

    The subject is the list, not the field: `jitter:` is a number *or* a pair,
    so "`jitter:` should have 2 items" would be false of the field. `kept` is
    the user's list cut to the maximum, already checked.
    """
    if field_name:
        subj = f"the list in `{field_name}:`"
    else:
        subj = subject or "this list"
    if minimum is not None and minimum == maximum:
        want = f"exactly {minimum} items" if minimum != 1 else "exactly one item"
    elif maximum is not None and count > maximum:
        want = f"at most {maximum} items" if maximum != 1 else "at most one item"
    else:
        want = f"at least {minimum} items" if minimum != 1 else "at least one item"
    keep = ""
    if maximum is not None:
        keep = f"the first {maximum} items" if maximum != 1 else "the first item"
    return Diagnostic(
        code="E-SCHEMA-009",
        message=f"{subj} should have {want}, but it has {count}",
        suggestions=_rewrite(f"keep {keep}:", field_name, kept),
    )


def schema_rejected_diagnostic(
    *, field_name: str | None, value: Any, reasons: Sequence[str]
) -> Diagnostic:
    """E-SCHEMA-006. A value the validator rejected and the analyzer could not explain.

    The JSON Schema is looser than the model at a few fields, so the analyzer
    can find nothing wrong with a program pydantic rejects. pydantic's own
    errors still say where and why; the reasons are quoted as the validator's.
    """
    subj = _subject(field_name, "")
    shown = yaml_value(value)
    message = f"{subj} has a value PDL does not accept"
    if shown:
        message += f": `{shown}`"
    return Diagnostic(
        code="E-SCHEMA-006",
        message=message,
        notes=[Note("note", f"the validator said: {reason}") for reason in reasons],
    )


# --------------------------------------------------------------------------
# Output parsers: E-PARSER-001 .. E-PARSER-007
# --------------------------------------------------------------------------
#
# A `parser:` reads a runtime value, usually a model's output. A line of it is
# shown in an `output:N | ` row, never a bare `N | ` row that would read as a
# line of the `.pdl` file. The location -- the `parser:` key -- is added by
# `located_message` when the error is printed.

_OUTPUT_GUTTER = "output"
_PARSER_KINDS = "use `json`, `jsonl`, `yaml`, `csv` or a `regex:` parser"


def _output_diagnostic(  # pylint: disable=too-many-arguments
    code: str,
    message: str,
    *,
    text: Any,
    line: int | None = None,
    col: int | None = None,
    label: str = "",
    gutter: str = _OUTPUT_GUTTER,
    suggestions: Sequence[Suggestion] = (),
) -> Diagnostic:
    diag = Diagnostic(
        code=code, message=message, gutter=gutter, suggestions=list(suggestions)
    )
    if isinstance(text, str) and line is not None:
        diag.spans = [Span(line=line, col=col, label=label, primary=True)]
        diag.source = text
    return diag


def parser_not_text_diagnostic(*, parser: str, value: Any) -> Diagnostic:
    """E-PARSER-001. A `parser:` applied to a value that is not text.

    Reported only once the parser has failed: `parser: csv` on `null` and
    `parser: json` on a list return a value today, and still do.
    """
    shape = _with_article(_yaml_shape(value))
    shown = yaml_value(value)
    message = f"{parser} needs text, but the block's result is {shape}"
    if shown:
        message += f": `{shown}`"
    return Diagnostic(
        code="E-PARSER-001",
        message=message,
        suggestions=[
            Suggestion(f"remove the `parser:`; the result is already {shape}.")
        ],
    )


def parser_failed_diagnostic(
    *, code: str, parser: str, detail: str, text: Any = None, line: int | None = None
) -> Diagnostic:
    """A parser gave up and PDL has nothing more precise to say than its reason."""
    return _output_diagnostic(
        code,
        f"{parser} could not parse the block's output: {detail}",
        text=text,
        line=line,
    )


def parser_jsonl_diagnostic(
    *, text: str, line: int, col: int | None, detail: str, whole_is_json: bool
) -> Diagnostic:
    """E-PARSER-002. One line of the output is not a JSON value on its own.

    `line` is the line of the output, which the parser knows and used to throw
    away: each line is decoded on its own, so the decoder always said line 1.
    """
    suggestions = []
    if whole_is_json:
        suggestions.append(
            Suggestion("the whole output is one JSON value; use `parser: json`.")
        )
    return _output_diagnostic(
        "E-PARSER-002",
        f"`parser: jsonl` could not parse line {line} of the block's output",
        text=text,
        line=line,
        col=col,
        label=detail,
        suggestions=suggestions,
    )


def parser_yaml_diagnostic(exc: yaml.YAMLError, text: str) -> Diagnostic:
    """E-PARSER-003. PyYAML's position, in the output's own lines."""
    message = "`parser: yaml` could not parse the block's output"
    mark = getattr(exc, "problem_mark", None)
    problem = str(getattr(exc, "problem", "") or "").strip()
    if mark is None or not problem:
        detail = str(exc).split("\n", 1)[0].strip()
        return Diagnostic(code="E-PARSER-003", message=f"{message}: {detail}")
    return _output_diagnostic(
        "E-PARSER-003",
        message,
        text=text,
        line=mark.line + 1,
        col=mark.column + 1,
        label=problem,
    )


def parser_csv_limit_diagnostic(*, text: str, limit: int, line: int) -> Diagnostic:
    """E-PARSER-004. A field over `csv`'s size limit: not a syntax error."""
    return _output_diagnostic(
        "E-PARSER-004",
        f"`parser: csv` cannot read a field longer than {limit} characters",
        text=text,
        line=max(line, 1),
    )


def parser_csv_quote_diagnostic(
    *, text: str, line: int | None, col: int | None
) -> Diagnostic:
    """E-PARSER-004. A quoted field that is never closed swallows the rest."""
    return _output_diagnostic(
        "E-PARSER-004",
        "`parser: csv` found a quoted field that is never closed",
        text=text,
        line=line,
        col=col,
        label="this quote is never closed",
        suggestions=[
            Suggestion('add the closing `"`, or remove the opening one.'),
        ],
    )


_UNCLOSED_GROUP = ("missing )", "unbalanced parenthesis")


def parser_regex_diagnostic(
    *, pattern: str, detail: str, line: int | None, col: int | None
) -> Diagnostic:
    """E-PARSER-005. The pattern does not compile; `re`'s position is shown in it.

    The single quotes in the help matter: `\\(` is not a valid escape in a
    double-quoted YAML string, so ``regex: "\\("`` would be a YAML error.
    """
    suggestions = []
    if any(marker in detail for marker in _UNCLOSED_GROUP):
        suggestions.append(
            Suggestion("close the group, or write `regex: '\\('` to match a `(`.")
        )
    return _output_diagnostic(
        "E-PARSER-005",
        "`regex:` is not a valid regular expression",
        text=pattern,
        line=line,
        col=col,
        label=detail,
        gutter="regex",
        suggestions=suggestions,
    )


def parser_group_diagnostic(*, name: str, groups: Sequence[str]) -> Diagnostic:
    """E-PARSER-006. A `spec:` key the pattern has no group for.

    `groups` are the pattern's named groups in pattern order, never a set, so
    the help cannot move with `PYTHONHASHSEED`.
    """
    if not groups:
        help_text = (
            f"name a group in the pattern, e.g. `(?P<{name}>...)`, or remove "
            "`spec:` to get the groups as a list."
        )
    elif len(groups) == 1:
        help_text = f"rename the key to `{groups[0]}`, the only group in the pattern."
    else:
        near = difflib.get_close_matches(name, list(groups), n=1, cutoff=0.7)
        if near:
            help_text = f"did you mean `{near[0]}`?"
        else:
            help_text = f"the pattern's groups are {_oxford(list(groups)[:5], 'and')}."
    return Diagnostic(
        code="E-PARSER-006",
        message=f"the `regex:` pattern has no group named `{name}`",
        suggestions=[Suggestion(help_text)],
    )


def parser_not_implemented_diagnostic() -> Diagnostic:
    """E-PARSER-007. `parser: {pdl: ...}` is in the schema but not implemented."""
    return Diagnostic(
        code="E-PARSER-007",
        message="`parser:` with a `pdl:` sub-program is not implemented",
        suggestions=[Suggestion(f"{_PARSER_KINDS}, or parse the output in `code:`.")],
    )


# --------------------------------------------------------------------------
# `code:` blocks: E-CODE-001, E-CODE-002, E-CODE-003
# --------------------------------------------------------------------------
#
# The block's own source is shown in `code:N` rows: a bare `N |` would read as
# a line of the `.pdl` file. The location -- the block's `code` key -- is added
# by `located_message` when the error is printed.

_CODE_GUTTER = "code"
_DETAIL_MAX = 300
"""About four wrapped lines of an exception's text, when it is too long for
the header."""
_HEADER_DETAIL_MAX = 60


def code_raised_diagnostic(  # pylint: disable=too-many-arguments
    *,
    error: str,
    detail: str,
    code: str,
    line: int | None = None,
    col: int | None = None,
    end_col: int | None = None,
    label: str = "",
    notes: Sequence[str] = (),
    help_text: str = "",
) -> Diagnostic:
    """E-CODE-001. Python code in a `code:` block raised, or did not compile.

    `error` is the exception type; `detail` its text. A short one-line detail
    goes on the header; anything longer becomes a paragraph of at most
    `_DETAIL_MAX` characters, so that a message from user code cannot become a
    wall.
    """
    first = detail.split("\n", 1)[0]
    rule = ""
    if detail and first == detail and len(first) <= _HEADER_DETAIL_MAX:
        message = f"{error}: {detail}"
    else:
        message = error
        rule = " ".join(detail.split())
        if len(rule) > _DETAIL_MAX:
            rule = rule[:_DETAIL_MAX].rstrip() + " ..."
    diag = Diagnostic(
        code="E-CODE-001",
        message=message,
        gutter=_CODE_GUTTER,
        notes=[Note("note", note) for note in notes],
        suggestions=[Suggestion(help_text)] if help_text else [],
    )
    if rule:
        diag.notes.insert(0, Note("rule", rule))
    if line is not None:
        diag.spans = [
            Span(line=line, col=col, end_col=end_col, label=label, primary=True)
        ]
        diag.source = code
    return diag


def code_missing_result_diagnostic(
    *, assigned: Sequence[str], printed: str | None
) -> Diagnostic:
    """E-CODE-002. The code ran, and never assigned `result`, the block's value.

    `assigned` are the names the code did bind, in the order it bound them.
    `printed` is the argument of the block's one `print(...)`, when it has one:
    the likeliest value the author meant to return.
    """
    suggestion: Suggestion | None = None
    if not assigned and printed is not None:
        suggestion = Suggestion(
            "assign the value instead of printing it:", f"result = {printed}"
        )
    elif len(assigned) == 1:
        suggestion = Suggestion(
            f"assign `{assigned[0]}` to `result`:", f"result = {assigned[0]}"
        )
    elif assigned:
        near = difflib.get_close_matches("result", list(assigned), n=1, cutoff=0.6)
        if near:
            suggestion = Suggestion(f"did you mean `result` instead of `{near[0]}`?")
    return Diagnostic(
        code="E-CODE-002",
        message="code block finished without assigning `result`",
        suggestions=[suggestion] if suggestion is not None else [],
    )


def command_failed_diagnostic(*, command: str, status: int) -> Diagnostic:
    """E-CODE-003. Its standard error was already printed, just above."""
    return Diagnostic(
        code="E-CODE-003",
        message=f"command `{command}` exited with status {status}",
    )


def command_not_found_diagnostic(*, command: str) -> Diagnostic:
    """E-CODE-003. `lang: command` names a program that is not on the `PATH`."""
    return Diagnostic(code="E-CODE-003", message=f"command not found: `{command}`")


# --------------------------------------------------------------------------
# Runtime: model calls, `contribute:`
# --------------------------------------------------------------------------

_MODEL_DETAIL_MAX = 100


def exception_text(exc: BaseException) -> str:
    """`ZeroDivisionError: division by zero`: the type and the first line of its text.

    Never the repr: `ConnectError('[Errno 111] Connection refused')` is Python
    quoting itself. A provider SDK can put a whole traceback in `str(exc)`, so
    only the first line is kept.
    """
    try:
        detail = str(exc).strip().split("\n", 1)[0].strip()
    except Exception:  # pylint: disable=broad-except
        detail = ""
    name = type(exc).__name__
    if not detail:
        return name
    if name in detail[: len(name) + 40]:
        # `litellm.BadRequestError: ...` already names itself.
        return detail
    return f"{name}: {detail}"


def model_call_message(model_id: str, detail: str) -> str:
    """`Error during '<model>' model call`, with the provider's text.

    On the header when it is short, as a paragraph below it when it is not:
    LiteLLM's messages run long, and a header is clipped at `HEADER_MAX`.
    """
    head = f"Error during '{model_id}' model call"
    if len(detail) <= _MODEL_DETAIL_MAX and "\n" not in detail:
        return f"{head}: {detail}"
    return head + "\n\n" + "\n".join(wrap(" ".join(detail.split())))


_CONTRIBUTE_TARGETS = ("result", "context", "stdout", "stderr")


def contribute_keys_diagnostic(*, keys: Sequence[str]) -> Diagnostic:
    """E-RUNTIME-007. A `contribute:` mapping entry names one target, not several."""
    count = f"{len(keys)}: {_oxford(keys, 'and')}" if keys else "none"
    suggestions = []
    if len(keys) > 1:
        suggestions.append(Suggestion("give each key its own item in the list."))
    return Diagnostic(
        code="E-RUNTIME-007",
        message=f"a `contribute:` entry should have one key, but this one has {count}",
        suggestions=suggestions,
    )


def contribute_unknown_diagnostic(
    *, target: str, aggregators: Sequence[str]
) -> Diagnostic:
    """E-RUNTIME-007. `contribute:` names nothing PDL can contribute to."""
    pool = list(_CONTRIBUTE_TARGETS) + [
        a for a in aggregators if a not in _CONTRIBUTE_TARGETS
    ]
    near = difflib.get_close_matches(target, pool, n=1, cutoff=0.7)
    if near:
        suggestion = Suggestion(f"did you mean `{near[0]}`?")
    else:
        suggestion = Suggestion(
            f"use {_oxford(list(_CONTRIBUTE_TARGETS))}, or the name of an aggregator."
        )
    return Diagnostic(
        code="E-RUNTIME-007",
        message=f"`contribute:` names `{target}`, which is not defined",
        suggestions=[suggestion],
    )


def contribute_not_aggregator_diagnostic(*, target: str, value: Any) -> Diagnostic:
    """E-RUNTIME-007. `contribute:` names a variable that holds no aggregator."""
    return Diagnostic(
        code="E-RUNTIME-007",
        message=(
            f"`contribute:` names `{target}`, which is "
            f"{_with_article(_yaml_shape(value))}, not an aggregator"
        ),
    )


# --------------------------------------------------------------------------
# Runtime: `call:`
# --------------------------------------------------------------------------


def call_not_a_function_diagnostic(
    value: Any, *, function_name: str | None = None
) -> Diagnostic:
    """E-RUNTIME-005. `call:` evaluated to something that is not a function.

    `function_name` is set when the value is a string naming a function in
    scope: the name was written without `${ }`.
    """
    suggestions = []
    if function_name is not None:
        suggestions.append(
            Suggestion(
                "write the function as an expression:",
                f"call: ${{ {function_name} }}",
            )
        )
    return Diagnostic(
        code="E-RUNTIME-005",
        message=f"`call:` should be a function, but {_found_value(value)}",
        suggestions=suggestions,
    )


# --------------------------------------------------------------------------
# Runtime: `for:`
# --------------------------------------------------------------------------


def for_not_a_list_diagnostic(*, name: str, value: Any) -> Diagnostic:
    """E-RUNTIME-012. A `for:` variable bound to something other than a list.

    A string or binary data is refused too: looping over one went character
    by character (or byte by byte), which is never what a `for:` over a
    single value meant.
    """
    suggestions = []
    if isinstance(value, str) and value:
        suggestions.append(
            Suggestion("to loop over its characters, use `${ ... | list }`.")
        )
    return Diagnostic(
        code="E-RUNTIME-012",
        message=f"`{name}:` in `for:` should be a list, but {_found_value(value)}",
        suggestions=suggestions,
    )


def _found_value(value: Any) -> str:
    """`_found` for a value a program produced, which need not be YAML."""
    if isinstance(value, (bytes, bytearray)):
        return f"it is binary data ({len(value)} bytes)"
    if value is None:
        return "it is null"
    if value == "":
        return "it is an empty string"
    if _yaml_shape(value) == "value":
        return f"it is a Python `{type(value).__name__}`"
    if isinstance(value, str) and yaml_value(value) and _reads_as_other_type(value):
        # `3` would read as a number: quote it, so "is a string" makes sense.
        return f"`{json.dumps(value)}` is a string"
    return _found(value)


def _reads_as_other_type(text: str) -> bool:
    """Whether `text`, written bare in YAML, would be something else than a string."""
    try:
        return not isinstance(yaml.safe_load(text), str)
    except yaml.YAMLError:
        return False


def for_lengths_diagnostic(*, lengths: Mapping[str, int]) -> Diagnostic:
    """E-RUNTIME-006. The lists of a `for:` over several variables differ in length.

    An empty `for:` lands here too: it has no length to loop for.
    """
    counts = [
        f"`{name}` has {count} item{'' if count == 1 else 's'}"
        for name, count in lengths.items()
    ]
    if not counts:
        return Diagnostic(
            code="E-RUNTIME-006", message="`for:` should name at least one list"
        )
    if len(counts) > 1:
        listed = ", ".join(counts[:-1]) + " and " + counts[-1]
    else:
        listed = "".join(counts)
    return Diagnostic(
        code="E-RUNTIME-006",
        message=f"the lists in `for:` should have the same length, but {listed}",
    )


# --------------------------------------------------------------------------
# Model blocks and `read:`: E-MODEL-005, E-RUNTIME-004
# --------------------------------------------------------------------------


def _not_a_message(value: Any) -> tuple[bool, Any]:
    """The first item of `value` that is not a message, if there is one."""
    if isinstance(value, (dict, PDLContext)):
        return False, None
    if isinstance(value, list):
        for item in value:
            found, bad = _not_a_message(item)
            if found:
                return True, bad
        return False, None
    return True, value


def model_input_diagnostic(value: Any) -> Diagnostic:
    """E-MODEL-005. A model block's `input:` produced neither text nor messages."""
    _, bad = _not_a_message(value)
    if isinstance(value, list):
        found = f"an item of the list is not a message: {_found_value(bad)}"
    else:
        found = _found_value(value)
    return Diagnostic(
        code="E-MODEL-005",
        message=(
            f"`input:` of a model block should be text or a list of messages, but {found}"
        ),
    )


def _parameters_rewrite(text: str) -> str:
    """`temperature=0, seed=1` as the mapping `{temperature: 0, seed: 1}`, or ``""``."""
    pairs = {}
    for item in text.replace(",", " ").split():
        name, equal, written = item.partition("=")
        if not equal or not name.isidentifier() or not written:
            return ""
        try:
            pairs[name] = yaml.safe_load(written)
        except yaml.YAMLError:
            return ""
    return yaml_value(pairs) if pairs else ""


def model_parameters_diagnostic(value: Any, *, rewrite: bool = True) -> Diagnostic:
    """E-MODEL-005. A model block's `parameters:` evaluated to something else than a mapping.

    `rewrite=False` when an expression computed the value: rewriting it as a
    mapping would not be a fix the user can paste over what they wrote.
    """
    suggestions = []
    if rewrite and isinstance(value, str):
        rewritten = _parameters_rewrite(value)
        if rewritten:
            suggestions.append(
                Suggestion("write it as a mapping:", f"parameters: {rewritten}")
            )
    return Diagnostic(
        code="E-MODEL-005",
        message=f"`parameters:` should be a mapping, but {_found_value(value)}",
        suggestions=suggestions,
    )


def read_file_diagnostic(path: Path, exc: Exception) -> Diagnostic:
    """E-RUNTIME-004. The file named by `read:` cannot be read as text.

    As in `source_read_diagnostic`, a directory is recognised with
    `Path.is_dir()`: Windows raises `PermissionError` when opening one.
    """
    if isinstance(exc, FileNotFoundError):
        reason = "no such file"
    elif path.is_dir():
        reason = "it is a directory, not a file"
    elif isinstance(exc, UnicodeDecodeError):
        reason = "it is not UTF-8 text"
    elif isinstance(exc, PermissionError):
        reason = "permission denied"
    else:
        reason = str(exc) or type(exc).__name__
    return Diagnostic(code="E-RUNTIME-004", message=f"cannot read `{path}`: {reason}")


# --------------------------------------------------------------------------
# Values a block cannot use: E-RUNTIME-013, E-RUNTIME-014, E-RUNTIME-015
# --------------------------------------------------------------------------


def max_iterations_diagnostic(value: Any) -> Diagnostic:
    """E-RUNTIME-013. `maxIterations:` evaluated to something that is not a count."""
    return Diagnostic(
        code="E-RUNTIME-013",
        message=f"`maxIterations:` should be an integer, but {_found_value(value)}",
    )


def object_item_diagnostic(value: Any, *, iteration: int | None = None) -> Diagnostic:
    """E-RUNTIME-014. A result merged into an object is not a mapping.

    `iteration` is set for a loop joined `as: object`, and is the 1-based
    iteration that produced the value; otherwise the value is an item of an
    `object:` list.
    """
    found = _found_value(value)
    if iteration is None:
        message = f"each item of `object:` should produce a mapping, but {found}"
    else:
        message = (
            "with `join: {as: object}`, each iteration should produce a mapping, "
            f"but in iteration {iteration} {found}"
        )
    return Diagnostic(code="E-RUNTIME-014", message=message)


RECURSION_MESSAGE = "the program recursed too deeply and was stopped"
"""E-RUNTIME-015. Python's recursion limit was reached, typically by a
function that calls itself without end."""


# --------------------------------------------------------------------------
# Expressions: E-EXPR-001, E-EXPR-003
# --------------------------------------------------------------------------

_EXPR_MAX = 60

_UNDEFINED_NAME = re.compile(r"'(?P<name>[^']+)' is undefined")
_NO_ATTRIBUTE = re.compile(
    r"'?(?P<kind>\w+)(?: object)?'? has no attribute '(?P<attr>[^']*)'"
)
_NO_ELEMENT = re.compile(r"(?P<kind>\w+)(?: object)? has no element (?P<index>.+)")

_PYTHON_KIND_NAMES = {
    "dict": "mapping",
    "list": "list",
    "tuple": "list",
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
}


def expression_text(expr: str) -> str:
    """An expression as quoted in a message header, on one line.

    A template written as a block scalar carries newlines; quoted raw, it split
    the header, and the `in` line landed in the middle of the message.
    """
    if "\n" not in expr:
        return expr
    return clip_line(" ".join(expr.split()), _EXPR_MAX)


def _kind_name(kind: str) -> str:
    name = _PYTHON_KIND_NAMES.get(kind)
    return _with_article(name) if name else f"a Python `{kind}`"


def undefined_value_text(text: str, names: Sequence[str]) -> str:
    """Jinja's message for an undefined value, in PDL's words.

    `text` is the message of Jinja's `UndefinedError`; `names` are the
    variables in scope, for a near miss on an undefined name. A message of
    another shape is returned as it is.
    """
    undefined = _UNDEFINED_NAME.fullmatch(text)
    if undefined:
        return text + _near_miss_help(undefined["name"], names)
    attribute = _NO_ATTRIBUTE.fullmatch(text)
    if attribute:
        return _no_attribute_text(attribute["kind"], attribute["attr"])
    element = _NO_ELEMENT.fullmatch(text)
    if element:
        return _no_element_text(element["kind"], element["index"])
    return text


def undefined_get_text(var: str, text: str, names: Sequence[str]) -> str | None:
    """A `get:` whose variable is not defined, or None for another failure.

    `text` is the message of Jinja's `UndefinedError`. Only a failure on the
    variable itself is reworded: `get:` takes a name, so quoting it back as an
    expression would show `${ }` the user did not write.
    """
    undefined = _UNDEFINED_NAME.fullmatch(text)
    root = re.split(r"[.\[]", var, maxsplit=1)[0].strip()
    if undefined is None or undefined["name"] != root:
        return None
    return f"`get:` names `{root}`, which is not defined" + _near_miss_help(root, names)


def _near_miss_help(name: str, names: Sequence[str]) -> str:
    close = difflib.get_close_matches(name, names, n=1, cutoff=0.7)
    return f"\n\n  help: did you mean `{close[0]}`?" if close else ""


def _no_attribute_text(kind: str, attr: str) -> str:
    if kind == "None":
        return f"the value is null, so it has no `{attr}`"
    if kind == "dict":
        return f"the mapping has no key `{attr}`"
    return f"{_kind_name(kind)} has no attribute `{attr}`"


def _no_element_text(kind: str, index: str) -> str:
    if kind == "None":
        return f"the value is null, so it has no item {index}"
    if kind == "dict":
        return f"the mapping has no key `{index}`"
    if kind == "str":
        return f"the string has no character at index {index}"
    if kind in ("list", "tuple"):
        return f"the list has no item at index {index}"
    return f"{_kind_name(kind)} has no item {index}"
