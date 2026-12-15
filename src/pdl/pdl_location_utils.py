"""Source locations: YAML marks and a per-file source registry.

* `load_with_marks` parses a PDL source through PyYAML's own composer and keeps
  the `start_mark`/`end_mark` PyYAML already computes for every node. That is an
  exact line **and** column for every mapping key and every sequence item, from
  the parser that decides what those things are. It replaces a regex line scan
  that split each line on `":"` and could not be right for a quoted key, a flow
  collection, a block scalar or a comment.
* The resulting map is per *file*, so it lives in a per-file `PdlSource` in the
  `SourceRegistry`, not inside every location value. `PdlLocationType` carries
  `(file, path, line, col)` and no table. A location that carried its own line
  table could be built from one file's path and another file's table, and
  `execute_call` did exactly that for every function body; with no table on the
  location, that combination is no longer expressible.
* `append` resolves the new path against that file's marks as it descends, so a
  location knows its own line at the moment it is built, from the one file it
  belongs to.
* Every source needs a key, including the ones with no file name. A string
  program is `<program>`; a program a running program produced is named for the
  route to it, `<program:hello.pdl#text[0].code>` (`nested_source_name`).

The registry is process-global because a location is a plain value that travels
into traces and exceptions and must stay cheap to copy; the alternative is
threading a parser handle through the ~40 functions that already thread `loc`.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any, Iterator, Mapping, Sequence

import yaml

from .pdl_ast import PdlLocationType
from .pdl_diagnostics import join_path

UNNAMED_SOURCE = "<program>"
"""What a source parsed from a string with no file name is called.

The registry needs a *key* for such a source, and the empty string cannot be
it. The empty string already means "no source at all": it is
`empty_block_location.file`, carried by every block of a program handed to
`exec_dict`, and by every location built before a file is known. Registering an
anonymous source under `""` makes those two meanings share an entry, and a
program with no source then reports line numbers belonging to whatever string
was parsed most recently. That was observed, not predicted: it turned
`tests/test_errors.py` from `line 0 - ` into `line 8 - ` as soon as another test
in the same process had parsed a string.

So `""` stays the unknown location, is never registered, and never resolves;
`<program>` is a real source with real marks. `get_loc_string` renders the first
as `line N - ` and the second as `<program>:N:C - `. The angle brackets are what
keep the name from being mistaken for a file; see `is_unnamed`.

A source that a *running* program produced -- the `code:` of a `lang: pdl` block
-- is not this. It gets a name of its own; see `nested_source_name`.
"""

NESTED_SOURCE_PREFIX = "<program:"
NESTED_SOURCE_SUFFIX = ">"


def is_unnamed(file: str) -> bool:
    """True for a location with no file the user could open.

    Three shapes qualify: `""` (no source at all), `<program>` (a string handed
    to `exec_str`), and `<program:...>` (a program a running program produced).
    The distinction that matters to a caller is not "does this have a name" but
    "may I tell the user to go and edit this path", and for all three the answer
    is no.
    """
    return file in ("", UNNAMED_SOURCE) or (
        file.startswith(NESTED_SOURCE_PREFIX) and file.endswith(NESTED_SOURCE_SUFFIX)
    )


def source_hint(file: str) -> str:
    """The part of `file` that identifies it *inside* a nested source's name.

    A real file name is its own hint. `<program>` has none -- there is only one
    of it, and `<program:<program>#...>` would nest brackets to say nothing. An
    already-nested name contributes its chain, so nesting composes left to right
    instead of one bracket per level.
    """
    if file in ("", UNNAMED_SOURCE):
        return ""
    if file.startswith(NESTED_SOURCE_PREFIX) and file.endswith(NESTED_SOURCE_SUFFIX):
        return file[len(NESTED_SOURCE_PREFIX) : -len(NESTED_SOURCE_SUFFIX)]
    return file


def nested_source_name(loc: PdlLocationType) -> str:
    """The registry key for a source found at `loc` inside another source.

    `loc` is the location of the *field holding the program text* -- the `code:`
    of a `lang: pdl` block -- so the name reads as a route to it:

        <program:hello.pdl#text[0].code>            a file's nested program
        <program:text[0].code>                      a string program's
        <program:hello.pdl#text[0].code#defs.f.code>    two levels down

    Without a name of its own, a nested program is parsed as `<program>`, and if
    the program that ran it was a string too, registering it evicts the
    container: every location the container builds afterwards resolves against
    the nested program's marks. Three properties, in the order they were argued
    for:

    * **Qualified by the containing file, not just the path.** Two different
      `.pdl` files with a `lang: pdl` block at the same path run in one process
      -- one importing the other, say -- would otherwise be handed the same key,
      which is the bug this naming exists to fix, moved rather than removed.
    * **Readable.** It is printed wherever the nested program's locations are,
      and it is what a user has to act on. `text[0].code` is where to go and
      look; a hash or a counter is unique and tells them nothing. The spelling
      is `join_path`'s, the same one a message's `  in <path>` line uses.
    * **Not mistakable for a file.** The angle brackets are `<program>`'s, and
      `is_unnamed` covers the whole family, so nothing invites the user to open
      a path that does not exist.

    `#` separates the containing source from the path within it, as in a URL
    fragment, and chains for deeper nesting. It cannot be `:`, which
    `get_loc_string` uses to attach the line and column.

    What this does **not** make unique: one site whose text changes between runs
    -- a `lang: pdl` block inside a `for:` loop, whose `code:` interpolates the
    loop variable -- keeps one name for every iteration. See
    `SourceRegistry.register` for what the registry does about that.
    """
    hint = source_hint(loc.file)
    inner = join_path(loc.path)
    chain = f"{hint}#{inner}" if hint and inner else hint or inner
    if not chain:
        return UNNAMED_SOURCE
    return f"{NESTED_SOURCE_PREFIX}{chain}{NESTED_SOURCE_SUFFIX}"


@dataclass(frozen=True)
class SourceMark:
    """Where one node of a PDL source begins and ends. 1-based, like an editor.

    `end_line`/`end_col` are PyYAML's `end_mark`, which for a block collection is
    the start of the token *after* it rather than the last character of the
    collection. Nothing reads an end position yet; it is recorded because
    underlining a span of source needs it, and recomputing it later would mean
    re-parsing.
    """

    line: int
    col: int
    end_line: int
    end_col: int


def _mark_of(node: yaml.nodes.Node) -> SourceMark:
    return SourceMark(
        line=node.start_mark.line + 1,
        col=node.start_mark.column + 1,
        end_line=node.end_mark.line + 1,
        end_col=node.end_mark.column + 1,
    )


def path_key(path: Sequence[str]) -> str:
    """The key a block path is recorded under: `str(list)`, as the old line map used."""
    return str(list(path))


def _walk(node: yaml.nodes.Node, path: list[str], out: dict[str, SourceMark]) -> None:
    """Record every child of `node`; `node` itself was recorded by the caller.

    A mapping entry is recorded at its **key**, not at its value: that is the
    position a user points at when asked where `text:` is, it is what the regex
    line map reported, and it is the only one of the two that exists for a field
    whose value is missing. The key's mark is paired with the *value's* end, so
    the span covers the whole entry.

    Non-scalar keys (`? [a, b]: x`) are skipped rather than stringified. They are
    legal YAML that PDL has no path syntax for, and inventing one would produce
    a path no `append` call site can ever look up.
    """
    if isinstance(node, yaml.nodes.MappingNode):
        for key_node, value_node in node.value:
            if not isinstance(key_node, yaml.nodes.ScalarNode):
                continue
            child = path + [str(key_node.value)]
            start = _mark_of(key_node)
            end = _mark_of(value_node)
            out[path_key(child)] = SourceMark(
                line=start.line,
                col=start.col,
                end_line=end.end_line,
                end_col=end.end_col,
            )
            _walk(value_node, child, out)
    elif isinstance(node, yaml.nodes.SequenceNode):
        for index, item_node in enumerate(node.value):
            child = path + [f"[{index}]"]
            out[path_key(child)] = _mark_of(item_node)
            _walk(item_node, child, out)


MERGE_KEY = "<<"
"""YAML's merge key, and the one key exempt from the duplicate-key rule.

`<<: *anchor` is not a mapping entry; it is an instruction to the constructor.
Two `<<:` lines merge two anchors and lose nothing (`_fold_merge_keys` makes
sure of it on every PyYAML version), so treating them as a duplicate would
break a working program.

The check runs on the composed graph, *before* `construct_document` calls
`flatten_mapping`, so a key that a merge contributes and the mapping also states
explicitly is likewise not seen as a duplicate. That is the other half of
keeping merges working, and it comes for free from where the check sits: after
flattening, the merged pairs are spliced into `node.value` in front of the
explicit ones and the override would be indistinguishable from a repeat.
"""


@dataclass(frozen=True)
class DuplicateKey:
    """One key written more than once in one YAML mapping.

    `first` and `again` are the marks of the key nodes themselves -- the first
    occurrence and the second -- which is the pair a diagnostic has to show for
    the report to be about anything more useful than "there is a duplicate".
    """

    key: str
    path: tuple[str, ...]
    """Block path of the *mapping*, so a diagnostic can say which one."""
    first: SourceMark
    again: SourceMark
    count: int
    """How many times the key appears in that mapping. At least 2."""
    siblings: tuple[str, ...]
    """Other keys repeated in the *same* mapping, in order of their repeat."""


class DuplicateKeyError(Exception):
    """`load_with_marks` refused to construct a document with a repeated key.

    Deliberately not a `yaml.YAMLError`, here or in the `PDLParseError` the
    parser turns it into: PyYAML parses the document without complaint and would
    hand back a dict. The rule is PDL's, layered on top, and a type that said
    "YAML" would send a reader looking for a syntax fault that no other YAML
    tool will confirm.

    It is a plain exception rather than a rendered message because this module
    is handed a *source*, never a file name, and a message with no file is
    exactly the thing the source registry exists to stop being built. The parser
    knows the name and wraps it; see `pdl_parser.duplicate_key_error`.
    """

    def __init__(self, duplicates: Sequence[DuplicateKey]):
        super().__init__(f"duplicate mapping key {duplicates[0].key!r}")
        self.duplicates = tuple(duplicates)
        """Every repeated key in the document, first in the file first."""
        self.duplicate = duplicates[0]
        """The one to report: the first a reader scrolling the file reaches."""

    @property
    def other_mappings(self) -> int:
        """How many *other* mappings also repeat a key.

        Counted by mapping, not by key: one other mapping that repeats two keys
        is one mapping. A mapping's block path identifies it, because the walk
        visits each node once even when aliases make it reachable twice.
        """
        here = self.duplicate.path
        return len({d.path for d in self.duplicates if d.path != here})


def _duplicate_keys_in(
    node: yaml.nodes.Node,
    path: tuple[str, ...],
    out: list[DuplicateKey],
    visited: set[int],
) -> None:
    """Collect duplicate keys from `node` and everything under it.

    Keys are compared as `(tag, value)` and not as the objects they construct
    to, which is a deliberate under-approximation. Construction is a pure
    function of a scalar's tag and its text, so two key nodes agreeing on both
    always build the same key and the check can never invent a duplicate that
    the constructed mapping would not have had. It does miss the reverse -- `1`
    and `+1` are both the integer `1` under different text -- and a missed
    duplicate leaves a program working exactly as it does today, where a
    false positive would stop one that does.

    `visited` is keyed on `id`, because an alias makes one node reachable by
    several paths: without it a shared node is re-scanned once per reference,
    and a recursive anchor (`&a {self: *a}`) does not terminate at all.
    """
    if id(node) in visited:
        return
    visited.add(id(node))
    if isinstance(node, yaml.nodes.SequenceNode):
        for index, item_node in enumerate(node.value):
            _duplicate_keys_in(item_node, path + (f"[{index}]",), out, visited)
        return
    if not isinstance(node, yaml.nodes.MappingNode):
        return

    first: dict[tuple[str, str], yaml.nodes.ScalarNode] = {}
    repeats: dict[tuple[str, str], list[yaml.nodes.ScalarNode]] = {}
    for key_node, _ in node.value:
        # Non-scalar keys (`? [a, b]: x`) are skipped for the same reason
        # `_walk` skips them: PDL has no path syntax for one, so there is
        # nothing a diagnostic could name.
        if not isinstance(key_node, yaml.nodes.ScalarNode):
            continue
        if str(key_node.value) == MERGE_KEY:
            continue
        identity = (str(key_node.tag), str(key_node.value))
        if identity in first:
            repeats.setdefault(identity, []).append(key_node)
        else:
            first[identity] = key_node

    repeated_names = [str(k.value) for k in (first[i] for i in repeats)]
    for position, identity in enumerate(repeats):
        again_nodes = repeats[identity]
        out.append(
            DuplicateKey(
                key=str(first[identity].value),
                path=path,
                first=_mark_of(first[identity]),
                again=_mark_of(again_nodes[0]),
                count=len(again_nodes) + 1,
                siblings=tuple(
                    name
                    for index, name in enumerate(repeated_names)
                    if index != position
                ),
            )
        )

    for key_node, value_node in node.value:
        if not isinstance(key_node, yaml.nodes.ScalarNode):
            continue
        _duplicate_keys_in(value_node, path + (str(key_node.value),), out, visited)


def find_duplicate_keys(node: yaml.nodes.Node) -> list[DuplicateKey]:
    """Every repeated mapping key in a composed document, first in the file first.

    Ordered by the position of the *second* occurrence rather than by the walk,
    so that "the first duplicate" means the first one a reader scrolling the
    file would reach. A depth-first order does not: a repeat nested under the
    document's first key would otherwise be reported before or after one between
    its first and third keys depending only on nesting depth.
    """
    out: list[DuplicateKey] = []
    _duplicate_keys_in(node, (), out, set())
    return sorted(out, key=lambda d: (d.again.line, d.again.col))


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _fold_merge_keys(
    loader: yaml.SafeLoader, node: yaml.nodes.Node, visited: set[int]
) -> None:
    """Apply a mapping's repeated `<<:` keys the same way on every PyYAML.

    PyYAML has given two `<<:` keys in one mapping three meanings: up to 6.0.3
    both merges apply and the later one wins a key they share; 6.0.4 keeps the
    earlier one on a shared key; 6.0.5 drops every merge but the last. This does
    what 6.0.3 did, before the constructor sees the mapping: each merged mapping
    is flattened by PyYAML's own `flatten_mapping`, and their pairs are put, in
    the order the `<<:` keys are written, ahead of the mapping's own pairs. The
    constructor keeps the last value of a key and the position of its first, so
    a later merge wins a shared key, an explicit key wins over every merge, and
    the keys come out in the order they are written.

    A mapping with one `<<:` is left to PyYAML, as is a merge whose value is
    neither a mapping nor a list, for PyYAML to report as it always has.
    """
    if id(node) in visited:
        return
    visited.add(id(node))
    if isinstance(node, yaml.nodes.SequenceNode):
        for item_node in node.value:
            _fold_merge_keys(loader, item_node, visited)
        return
    if not isinstance(node, yaml.nodes.MappingNode):
        return
    for key_node, value_node in node.value:
        _fold_merge_keys(loader, key_node, visited)
        _fold_merge_keys(loader, value_node, visited)
    merges = [value for key, value in node.value if key.tag == _MERGE_TAG]
    if len(merges) < 2:
        return
    merged: list[tuple[yaml.nodes.Node, yaml.nodes.Node]] = []
    for value_node in merges:
        if isinstance(value_node, yaml.nodes.MappingNode):
            source = value_node
        elif isinstance(value_node, yaml.nodes.SequenceNode):
            # One `<<:` with a list keeps PyYAML's meaning for a list.
            merge_key = next(key for key, value in node.value if value is value_node)
            source = yaml.nodes.MappingNode(
                "tag:yaml.org,2002:map",
                [(merge_key, value_node)],
                value_node.start_mark,
                value_node.end_mark,
            )
        else:
            return
        loader.flatten_mapping(source)
        merged.extend(source.value)
    node.value = merged + [pair for pair in node.value if pair[0].tag != _MERGE_TAG]


def load_with_marks(source: str) -> tuple[Any, dict[str, SourceMark]]:
    """Parse a PDL source, returning the same data as `yaml.safe_load` plus marks.

    Composing the node graph first and constructing from it is what
    `yaml.safe_load` does internally; the only difference here is that the graph
    is kept long enough to read the marks off it. Every `yaml.YAMLError`
    `safe_load` raises is raised from the same places, with the same marks, so
    the parser's error handling is unaffected.

    One thing it does that `safe_load` does not: a repeated mapping key raises
    `DuplicateKeyError` instead of constructing a dict that quietly holds the
    last value only. The check has to be here and not in the constructor,
    because this is the last moment at which both occurrences still exist.

    An alias makes the same node reachable by more than one path. Both paths are
    recorded and both point at the anchor's definition site, which is where the
    text actually is.
    """
    loader = yaml.SafeLoader(source)
    try:
        node = loader.get_single_node()
        if node is None:
            return None, {}
        duplicates = find_duplicate_keys(node)
        if duplicates:
            raise DuplicateKeyError(duplicates)
        marks = {path_key([]): _mark_of(node)}
        _walk(node, [], marks)
        _fold_merge_keys(loader, node, set())
        return loader.construct_document(node), marks
    finally:
        loader.dispose()


@dataclass(frozen=True)
class PdlSource:
    """One parsed PDL source: its text, and where each block path sits in it."""

    file: str
    text: str
    marks: Mapping[str, SourceMark]
    contested: bool = False
    """Some *other* text was registered under this name earlier in the run.

    Set by `SourceRegistry.register`, never cleared. It does not make the marks
    below wrong -- they are this text's -- but it does mean a location built
    before the change names a source whose text has moved underneath it, and
    nothing recorded on a location says which of the two it meant. `text_of`
    therefore stops answering for a contested name; see there.
    """

    def mark(self, path: Sequence[str]) -> SourceMark | None:
        """The mark recorded for exactly this path, or None."""
        return self.marks.get(path_key(path))


class SourceRegistry:
    """Parsed sources by file name, for the data that is per-file, not per-node.

    Keyed by the same string that ends up in `PdlLocationType.file`, so a
    location can always find its own source and can never be resolved against
    another file's.

    A key is *not* guaranteed to name one text for the length of a run, and the
    registry is explicit about that rather than pretending otherwise. Two cases
    remain after `nested_source_name` gave every nested program a key of its own:

    * one nested site whose text changes between iterations -- a `lang: pdl`
      block in a `for:` loop whose `code:` interpolates the loop variable;
    * two threads each running `exec_str`, both of them `<program>`.

    `register` detects the second registration of a *different* text and marks
    the entry `contested`. Line and column are unaffected: they are resolved
    when a location is built, against the marks in force at that moment, and are
    frozen on the location from then on. What a contested key costs is the
    *text*, which a renderer would read much later; see `text_of`.
    """

    def __init__(self) -> None:
        self._sources: dict[str, PdlSource] = {}
        self._lock = threading.Lock()

    def register(
        self, file: str, text: str, marks: Mapping[str, SourceMark]
    ) -> PdlSource:
        """Record a parsed source, or re-assert one already recorded.

        Re-registering the identical text is a no-op that returns the existing
        entry -- marks are a pure function of the text, so there is nothing to
        update, and skipping the rebuild is what makes it cheap enough for
        `parse_str` to call on every hit of its own cache. That call matters:
        without it, a cached re-parse of text A would leave the registry holding
        text B's marks, and every location built during that run of A would
        resolve against them.
        """
        with self._lock:
            existing = self._sources.get(file)
            if existing is not None and existing.text == text:
                return existing
            source = PdlSource(
                file=file,
                text=text,
                marks=dict(marks),
                contested=existing is not None,
            )
            self._sources[file] = source
            return source

    def get(self, file: str) -> PdlSource | None:
        with self._lock:
            return self._sources.get(file)

    def text_of(self, file: str) -> str | None:
        """The source text of a file, for quoting it at render time.

        `None` for a contested name, where the honest answer is that the
        registry no longer knows which text a given location meant. An excerpt
        drawn from the wrong text is not a smaller error than no excerpt: the
        line number is right, the line quoted under it is some other program's,
        and nothing on the page says so.

        A renderer that captures the source text when its message is *built*,
        rather than reading it back here later, is not affected by any of this,
        and is the pattern to prefer.
        """
        source = self.get(file)
        if source is None or source.contested:
            return None
        return source.text

    def mark(self, file: str, path: Sequence[str]) -> SourceMark | None:
        source = self.get(file)
        return None if source is None else source.mark(path)

    def clear(self) -> None:
        with self._lock:
            self._sources.clear()

    def __iter__(self) -> Iterator[str]:
        with self._lock:
            return iter(list(self._sources))


SOURCES = SourceRegistry()
"""The process-wide registry. `parse_str` fills it; `append` reads it."""


def register_source(file: str, text: str, marks: Mapping[str, SourceMark]) -> PdlSource:
    return SOURCES.register(file, text, marks)


def get_source(file: str) -> PdlSource | None:
    return SOURCES.get(file)


def source_text(file: str) -> str | None:
    return SOURCES.text_of(file)


def program_location(file: str, marks: Mapping[str, SourceMark]) -> PdlLocationType:
    """The location of a whole program: its root node, path `[]`.

    The root has a mark like any other node, which is why a top-level block no
    longer reports line 0. The old `get_line` returned a literal `0` for the
    empty path, and `tests/test_line_table.py` asserted it twice.
    """
    root = marks.get(path_key([]))
    return PdlLocationType(
        file=file,
        path=[],
        line=0 if root is None else root.line,
        col=0 if root is None else root.col,
    )


def append(loc: PdlLocationType, seg: str) -> PdlLocationType:
    """Descend one segment, resolving the new position from `loc`'s own file.

    An exact mark or nothing. On a miss the parent's line and column are carried
    down unchanged, which is the answer the old line map's ancestor walk gave,
    reached here without a second lookup because the parent's position was
    resolved the same way when it was built. With real marks a miss means the
    path does not exist in the source at all -- a synthetic segment, or a block
    built at runtime -- and the enclosing block's position is the honest answer.
    """
    path = loc.path + [seg]
    mark = SOURCES.mark(loc.file, path)
    if mark is None:
        return PdlLocationType(file=loc.file, path=path, line=loc.line, col=loc.col)
    return PdlLocationType(file=loc.file, path=path, line=mark.line, col=mark.col)


def get_loc_string(loc: PdlLocationType) -> str:
    """`file:line:col - `, the prefix every location-carrying message is built from.

    The line and column are both from the one YAML mark `append` resolved for the
    block the path names, so they always point at the same place: the start of
    that block's key or sequence item. Where the construct is coarser than the
    fault inside it -- a `code:` key whose failing statement is three lines down
    -- the column is as coarse as the line beside it, no more and no less.

    `0` means unknown on `PdlLocationType`, so an unknown column is left out
    rather than printed as `:0`, a position no 1-based file has. A *known*
    column is always printed.

    `line N - `, with no file, is reserved for a location with no source at all:
    a program built as a dict, or a block reached before any file was known.
    Those locations have no marks, so in practice they have no column either. A
    program parsed from a string has a source and says so, as `<program>:N:C - `.

    The block path is not part of the prefix: it goes on a line of its own, and a
    prefix cannot put a line after the text it prefixes. `located_message`
    builds the whole header and is what a message site should call.
    """
    col = ":" + str(loc.col) if loc.col else ""
    if loc.file == "":
        return "line " + str(loc.line) + col + " - "
    return loc.file + ":" + str(loc.line) + col + " - "


def split_located(text: str, file: str) -> tuple[PdlLocationType, str] | None:
    """Undo `get_loc_string` on the first line of a located message.

    For a type error that already carries its own header: raising it under a
    second one printed two headers for one fault. The returned location has an
    empty path, because the `  in <path>` line is still in the message body.
    `None` when the text was not headed for `file`.
    """
    head, newline, rest = text.partition("\n")
    prefix = f"{file}:" if file else "line "
    if not head.startswith(prefix):
        return None
    match = re.match(r"(\d+)(?::(\d+))? - ", head[len(prefix) :])
    if match is None:
        return None
    loc = PdlLocationType(
        path=[],
        file=file,
        line=int(match.group(1)),
        col=int(match.group(2) or 0),
    )
    return loc, head[len(prefix) + match.end() :] + newline + rest


def located_message(
    loc: PdlLocationType, message: str, *, has_body: bool = True
) -> str:
    """A message under its location: the `file:line:col - ` prefix and an `in` line.

        hello.pdl:4:7 - Missing required field: return
          in defs.f

    The path names the block the message is about, spelled the way PDL writes
    paths (`join_path`). The line and column say where to look; the path says
    which block that is, which a line number alone leaves the reader to work out
    by counting indentation.

    By default the `in` line goes after the *first* line of `message`, not after
    all of it. A runtime message can carry a multi-line body -- the retry notice
    includes a whole traceback, a type error lists one problem per line -- and
    the path qualifies the header, so it belongs directly under it.

    `has_body=False` is for a message that is one statement, even when it spans
    lines: the schema messages quote the offending value with `str(data)`, and a
    block scalar's newlines come with it. Splitting after the first line there
    would put the `in` line in the middle of the quoted value, so it goes after
    the whole message instead.

    An empty path emits no `in` line. A message about the program as a whole has
    path `[]`, and `  in ` with nothing after it would name no block at all.
    """
    if has_body:
        head, newline, rest = message.partition("\n")
    else:
        head, newline, rest = message, "", ""
    out = get_loc_string(loc) + head
    path = join_path(loc.path)
    if path:
        out += "\n  in " + path
    return out + newline + rest


def with_chain_note(message: str, kind: str, loc: PdlLocationType | None) -> str:
    """`message` with a `note:` line naming the block it was reached through.

        prog.pdl:5:7 - Error during the evaluation of ${ nope }: ...
          in defs.f.return
          note: called from prog.pdl:9:5 (in text[0].call)

    An error in a function body or an included file is reported where it is,
    which says nothing of the `call:` or `include:` that ran it. Each level
    adds a note, innermost first; a note that repeats the one before it (a
    function calling itself) is left out.
    """
    if loc is None or not loc.line:
        return message
    where = get_loc_string(loc).rstrip(" -")
    path = join_path(loc.path)
    if path:
        where += f" (in {path})"
    note = f"  note: {kind} {where}"
    if message.endswith(note):
        return message
    last_line = message.rsplit("\n", 1)[-1]
    if "\n\n" in message and not last_line.startswith("  note: "):
        # After a body (an excerpt, a help line), keep the blank line before it.
        return message.rstrip("\n") + "\n\n" + note
    return message + "\n" + note
