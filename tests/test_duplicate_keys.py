"""A mapping key written more than once is rejected rather than silently dropped.

PyYAML accepts `text: a` twice and builds a mapping holding the second value, so
before this rule a PDL program could lose a block with nothing said. The check
reads the composed node graph -- the only moment both occurrences still exist --
in `load_with_marks`, and the parser words it as a `PDLDuplicateKeyError`.

The detection cases are mostly about what must *not* be rejected: merge keys,
aliases, and keys that only look alike. A false positive stops a program that
works today; a missed repeat leaves one working exactly as before.
"""

from pathlib import Path

import pytest
import yaml

from pdl.pdl import exec_file, exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_interpreter import empty_scope, generate
from pdl.pdl_location_utils import (
    DuplicateKeyError,
    find_duplicate_keys,
    join_path,
    load_with_marks,
)
from pdl.pdl_parser import PDLDuplicateKeyError, PDLParseError, parse_str

# --------------------------------------------------------------------------
# Detection
# --------------------------------------------------------------------------


def compose(source: str) -> yaml.nodes.Node:
    """The composed node graph -- what the check reads, before construction."""
    loader = yaml.SafeLoader(source)
    try:
        node = loader.get_single_node()
    finally:
        loader.dispose()
    assert node is not None
    return node


def duplicates_in(source: str) -> list[tuple[str, int, int, int]]:
    """`(key, first line, second line, count)` for each repeat, in file order."""
    return [
        (d.key, d.first.line, d.again.line, d.count)
        for d in find_duplicate_keys(compose(source))
    ]


def test_a_repeated_key_carries_both_positions():
    assert duplicates_in("text: hello\ntext: world\n") == [("text", 1, 2, 2)]


def test_a_repeat_is_found_at_any_depth():
    """The whole graph is walked, not just the document's root mapping."""
    source = "text:\n  - model: m\n    input: a\n    input: b\n"
    found = find_duplicate_keys(compose(source))
    assert [(d.key, d.path) for d in found] == [("input", ("text", "[0]"))]
    # The path is the *mapping's*, so a message can name the block it is in.
    assert join_path(found[0].path) == "text[0]"


def test_a_repeat_inside_a_flow_mapping_is_found_with_its_column():
    (found,) = find_duplicate_keys(compose("data: {x: 1, x: 2}\n"))
    assert (found.first.line, found.first.col) == (1, 8)
    assert (found.again.line, found.again.col) == (1, 14)


def test_a_quoted_and_a_plain_spelling_of_one_key_are_a_repeat():
    """Both are the string `text`, so the constructed mapping keeps one."""
    assert duplicates_in("text: a\n'text': b\n") == [("text", 1, 2, 2)]


def test_repeats_are_ordered_by_their_second_occurrence():
    """Not by the walk: "the first duplicate" means the first one in the file.

    The walk sees the root mapping's own keys before it descends, so a
    depth-first order would report `defs` -- whose second occurrence is on the
    last line -- ahead of the nested `k` on line 3. The repeat a reader
    scrolling the file reaches first is `k`, and that is the one reported.
    """
    source = "defs:\n  k: 1\n  k: 2\ntext: x\ndefs: {}\n"
    assert duplicates_in(source) == [("k", 2, 3, 2), ("defs", 1, 5, 2)]


def test_a_key_repeated_three_times_is_counted_and_shows_the_first_two():
    (found,) = find_duplicate_keys(compose("text: a\ntext: b\ntext: c\n"))
    assert (found.count, found.first.line, found.again.line) == (3, 1, 2)


def test_two_repeated_keys_in_one_mapping_name_each_other():
    first, second = find_duplicate_keys(compose("a: 1\nb: 2\na: 3\nb: 4\n"))
    assert (first.key, first.siblings) == ("a", ("b",))
    assert (second.key, second.siblings) == ("b", ("a",))


def test_a_merge_key_may_be_written_twice():
    """`<<:` is not a mapping entry. Two of them are a union that loses
    nothing, so treating them as a repeat would reject a program that works.

    PyYAML 6.0.5 keeps only the last one; `load_with_marks` applies both on
    every version."""
    source = "x: &x {a: 1}\ny: &y {b: 2}\nz:\n  <<: *x\n  <<: *y\n"
    assert find_duplicate_keys(compose(source)) == []
    assert load_with_marks(source)[0]["z"] == {"a": 1, "b": 2}


ANCHORS = "x: &x {a: 1, k: x}\ny: &y {b: 2, k: y}\nc: &c {c: 3, k: c}\n"


@pytest.mark.parametrize(
    "body, expected",
    [
        # A later merge wins a key both give.
        ("<<: *x\n  <<: *y", {"a": 1, "b": 2, "k": "y"}),
        ("<<: *y\n  <<: *x", {"b": 2, "a": 1, "k": "x"}),
        # An explicit key wins over every merge, wherever it is written.
        ("<<: *x\n  k: own\n  <<: *y", {"a": 1, "b": 2, "k": "own"}),
        # A list keeps its own rule, earlier item first; a later `<<:` still wins.
        ("<<: [*x, *y]\n  <<: *c", {"a": 1, "b": 2, "c": 3, "k": "c"}),
        ("<<: *c\n  <<: {d: 4}", {"c": 3, "k": "c", "d": 4}),
    ],
)
def test_repeated_merge_keys_mean_the_same_on_every_pyyaml(body, expected):
    assert load_with_marks(f"{ANCHORS}z:\n  {body}\n")[0]["z"] == expected


def test_repeated_merge_keys_keep_the_written_order():
    source = "s: &s {role: helper, tone: plain}\nz:\n  <<: *s\n  <<: {extra: 1}\n"
    assert list(load_with_marks(source)[0]["z"]) == ["role", "tone", "extra"]


def test_a_merged_mapping_may_itself_repeat_merge_keys():
    source = (
        "x: &x {a: 1}\n"
        "y: &y {<<: *x, b: 2}\n"
        "w: &w {<<: *x, <<: *y, d: 4}\n"
        "z:\n  <<: *w\n  <<: {e: 5}\n  f: 6\n"
    )
    assert load_with_marks(source)[0]["z"] == {"a": 1, "b": 2, "d": 4, "e": 5, "f": 6}


def test_a_merge_of_a_scalar_is_still_reported_by_pyyaml():
    with pytest.raises(yaml.constructor.ConstructorError):
        load_with_marks("x: &x {a: 1}\nz:\n  <<: *x\n  <<: 3\n")


def test_a_merged_key_may_be_overridden_explicitly():
    """The ordinary reason to use a merge key at all.

    It survives only because the check runs *before* `construct_document` calls
    `flatten_mapping`: afterwards the merged pairs are spliced into the node's
    value ahead of the explicit ones, and the override is indistinguishable
    from a repeat.
    """
    source = "base: &b\n  role: helper\n  tone: plain\nuse:\n  <<: *b\n  tone: brisk\n"
    assert find_duplicate_keys(compose(source)) == []
    assert load_with_marks(source)[0]["use"] == {"role": "helper", "tone": "brisk"}


def test_one_anchor_referenced_twice_is_scanned_once():
    source = "a: &a\n  k: 1\nb: *a\nc: *a\n"
    assert find_duplicate_keys(compose(source)) == []


def test_the_walk_terminates_on_a_recursive_anchor():
    """An alias can make the graph cyclic; the `id`-keyed visited set is why
    this returns rather than exhausting the stack."""
    assert find_duplicate_keys(compose("a: &a\n  self: *a\n")) == []


def test_keys_that_build_different_objects_are_not_a_repeat():
    """Compared as `(tag, value)`, so `1:` and `"1":` are two keys -- which is
    what the constructed mapping holds."""
    assert find_duplicate_keys(compose('a:\n  1: x\n  "1": y\n')) == []
    assert load_with_marks('a:\n  1: x\n  "1": y\n')[0] == {"a": {1: "x", "1": "y"}}


def test_a_non_scalar_key_is_skipped_rather_than_stringified():
    """PDL has no path syntax for `? [a, b]:`, so there is nothing a message
    could name. A missed repeat leaves a program working."""
    assert find_duplicate_keys(compose("? [a, b]\n: 1\n? [a, b]\n: 2\n")) == []


def test_load_with_marks_refuses_to_construct_a_document_with_a_repeat():
    with pytest.raises(DuplicateKeyError) as caught:
        load_with_marks("text: hello\ntext: world\n")
    assert caught.value.duplicate.key == "text"
    assert len(caught.value.duplicates) == 1


def test_other_mappings_are_counted_by_mapping_not_by_key():
    """One other mapping repeating two keys is *one* other mapping."""
    source = "text: a\ntext: b\ndefs:\n  x: 1\n  x: 2\n  y: 1\n  y: 2\n"
    with pytest.raises(DuplicateKeyError) as caught:
        load_with_marks(source)
    assert caught.value.duplicate.key == "text"
    assert len(caught.value.duplicates) == 3
    assert caught.value.other_mappings == 1


# --------------------------------------------------------------------------
# What the user is told
# --------------------------------------------------------------------------


def message_of(source: str, file_name: str | None = "prog.pdl") -> str:
    with pytest.raises(PDLDuplicateKeyError) as caught:
        parse_str(source, file_name=file_name)
    assert str(caught.value) == caught.value.text
    return caught.value.text


def flat(text: str) -> str:
    """The text with its prose wrapping collapsed."""
    return " ".join(text.split())


def test_the_message_points_at_both_occurrences():
    source = "description: demo\ndefs:\n  greeting: Hello\n  greeting: Bye\ntext: hi\n"
    assert message_of(source) == "\n".join(
        [
            "prog.pdl:4:3 - the key `greeting` is written twice in the same mapping",
            "  in defs.greeting",
            "",
            "3 |   greeting: Hello",
            "  |   ^ first written here",
            "4 |   greeting: Bye",
            "  |   ^ written again here",
            "",
            "  A YAML mapping gives each key one value. Most YAML readers accept a key",
            "  written more than once and silently keep the last value, discarding the ones",
            "  before it; PDL rejects the program instead of choosing between them for you.",
            "",
            "  help: remove one of them, or merge them into a single `greeting:`.",
        ]
    )


def test_a_repeat_at_the_top_level_has_a_path_too():
    """The path names the repeated key, so even the root mapping has one."""
    assert message_of("text: hello\ntext: world\n").split("\n")[:2] == [
        "prog.pdl:2:1 - the key `text` is written twice in the same mapping",
        "  in text",
    ]


def test_a_string_program_is_named_as_one():
    assert message_of("text: hello\ntext: world\n", file_name=None).startswith(
        "<program>:2:1 - the key `text` is written twice"
    )


def test_three_occurrences_say_so_and_ask_for_all_but_one():
    message = flat(message_of("text: a\ntext: b\ntext: c\n"))
    assert message.startswith("prog.pdl:2:1 - the key `text` is written 3 times")
    assert "note: `text` is written 3 times here; the two shown above are" in message
    assert "help: remove all but one, or merge them into a single `text:`." in message


def test_more_repeats_are_counted_not_listed():
    """The header and both positions describe one pair; the rest are counts."""
    source = (
        "a: 1\nb: 2\nc: 3\na: 4\nb: 5\nc: 6\ndefs:\n  x: 1\n  x: 2\n  y: 1\n  y: 2\n"
    )
    message = message_of(source)
    assert message.startswith("prog.pdl:4:1 - the key `a` is written twice")
    assert message.splitlines()[-3:] == [
        "  note: `b` and `c` are also written more than once in this mapping.",
        "  note: 1 other mapping in this program has a repeated key too.",
        "  help: remove one of them, or merge them into a single `a:`.",
    ]


def test_a_long_or_multi_line_key_is_quoted_on_one_line():
    key = "a very long key that goes on " * 3
    source = f"? |\n  {key}\n: 1\n? |\n  {key}\n: 2\n"
    head, path = message_of(source).split("\n")[:2]
    assert "`a very long key that goes on a very lon…`" in head
    assert path == "  in a very long key that goes on a very lon…"


def test_a_duplicate_key_is_not_a_yaml_error():
    """PyYAML parses the document, so nothing may claim it is malformed YAML.

    `except yaml.YAMLError` around `parse_file` means "this document is not
    YAML", and a user who checks the same file with another YAML tool will be
    told that it is. The rule is PDL's, so the class is PDL's alone.
    """
    assert issubclass(PDLDuplicateKeyError, PDLParseError)
    assert not issubclass(PDLDuplicateKeyError, yaml.YAMLError)
    assert yaml.safe_load("text: hello\ntext: world\n") == {"text": "world"}
    message = message_of("text: hello\ntext: world\n")
    assert "invalid" not in message and "not valid" not in message


# --------------------------------------------------------------------------
# Every way a program is parsed
# --------------------------------------------------------------------------


def test_the_cli_reports_it_and_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    program = tmp_path / "dup.pdl"
    program.write_text("text: hello\ntext: world\n", encoding="utf-8")
    assert generate(program, None, empty_scope, None) == 1
    err = capsys.readouterr().err
    assert f"{program}:2:1 - the key `text` is written twice" in err
    assert "1 | text: hello\n  | ^ first written here" in err


def test_exec_file_and_exec_str_raise_a_parse_error(tmp_path: Path):
    program = tmp_path / "dup.pdl"
    program.write_text("text: hello\ntext: world\n", encoding="utf-8")
    with pytest.raises(PDLParseError):
        exec_file(str(program))
    with pytest.raises(PDLParseError):
        exec_str("text: hello\ntext: world\n")


def test_an_included_file_with_a_repeat_fails_the_include(tmp_path: Path):
    (tmp_path / "part.pdl").write_text("text: a\ntext: b\n", encoding="utf-8")
    main = tmp_path / "main.pdl"
    main.write_text("include: part.pdl\n", encoding="utf-8")
    with pytest.raises(PDLRuntimeError) as caught:
        exec_file(str(main))
    assert caught.value.message.startswith(
        "cannot include `part.pdl`: it is not a valid PDL program\n\n"
    )
    assert "the key `text` is written twice" in caught.value.message


def test_a_nested_pdl_program_with_a_repeat_fails_the_block():
    """`lang: pdl` code goes through the same parser."""
    source = "lang: pdl\ncode: |\n  text: a\n  text: b\n"
    with pytest.raises(PDLRuntimeError):
        exec_str(source)


def test_yaml_parsed_as_data_may_still_repeat_a_key():
    """Out of scope on purpose: `parser: yaml` reads data, not program text.

    Pinned so the asymmetry is a choice on the record, and so that widening the
    rule later has to be done on purpose.
    """
    assert exec_str('text: "a: 1\\na: 2\\n"\nparser: yaml\n') == {"a": 2}
