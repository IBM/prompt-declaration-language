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
import textwrap
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import yaml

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

    width = max(len(str(s.line)) for s in spans)
    out: list[str] = []
    previous: int | None = None
    for span in spans:
        if previous is not None and span.line > previous + 1:
            out.append("...")
        text, col = _clip(src[span.line - 1].replace("\t", " "), span.col)
        out.append(f"{str(span.line).rjust(width)} | {text}".rstrip())
        if col is not None and col >= 1:
            caret = " " * width + " | " + " " * display_width(text[: col - 1]) + "^"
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
