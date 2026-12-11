"""The rendering contract of `pdl_diagnostics.render`.

The golden corpus in `tests/errors/corpus/` pins whole diagnostics as users see
them; these pin the layout rules underneath, one at a time, so a change to one
rule fails here with a name instead of across a dozen goldens.
"""

from pdl.pdl_diagnostics import (
    CLIP_MARK,
    HEADER_MAX,
    WIDTH,
    Diagnostic,
    Note,
    Span,
    Suggestion,
    display_width,
    join_path,
    render,
    wrap,
)


def test_header_carries_file_line_and_column_of_the_primary_span():
    diag = Diagnostic(
        code="T",
        message="boom",
        file="prog.pdl",
        spans=[Span(line=1, col=2), Span(line=3, col=4, primary=True)],
    )
    assert render(diag).splitlines()[0] == "prog.pdl:3:4 - boom"


def test_header_drops_what_it_does_not_know():
    assert render(Diagnostic(code="T", message="m", file="f")) == "f - m"
    no_col = Diagnostic(code="T", message="m", file="f", spans=[Span(line=2)])
    assert render(no_col) == "f:2 - m"
    assert render(Diagnostic(code="T", message="m")) == "m"


def test_a_diagnostic_about_the_file_itself_has_no_prefix():
    diag = Diagnostic(code="T", message="cannot read", file="x", show_location=False)
    assert render(diag) == "cannot read"


def test_block_path_is_rendered_under_the_header():
    diag = Diagnostic(
        code="T", message="m", file="f", block_path=["text", "[0]", "code"]
    )
    assert render(diag).splitlines() == ["f - m", "  in text[0].code"]


def test_join_path_writes_indices_without_a_dot():
    assert join_path(["defs", "f", "return"]) == "defs.f.return"
    assert join_path(["text", "[1]", "[2]", "model"]) == "text[1][2].model"


def test_excerpt_carets_labels_and_elision():
    source = "a: 1\nb: 2\nc: 3\nd: 4\n"
    diag = Diagnostic(
        code="T",
        message="m",
        file="f",
        source=source,
        spans=[
            Span(line=4, col=1, label="second", primary=True),
            Span(line=1, col=4, label="first"),
        ],
    )
    assert render(diag) == "\n".join(
        [
            "f:4:1 - m",
            "",
            "1 | a: 1",
            "  |    ^ first",
            "...",
            "4 | d: 4",
            "  | ^ second",
        ]
    )


def test_adjacent_lines_are_not_elided_and_the_gutter_is_aligned():
    source = "\n".join(f"line {i}" for i in range(1, 11))
    diag = Diagnostic(
        code="T",
        message="m",
        file="f",
        source=source,
        spans=[Span(line=9, col=1), Span(line=10, col=1, primary=True)],
    )
    assert render(diag).splitlines()[2:] == [
        " 9 | line 9",
        "   | ^",
        "10 | line 10",
        "   | ^",
    ]


def test_at_most_two_spans_are_shown_and_out_of_range_ones_are_dropped():
    diag = Diagnostic(
        code="T",
        message="m",
        file="f",
        source="a\nb\nc\n",
        spans=[Span(line=9), Span(line=1, col=1), Span(line=2, col=1), Span(line=3)],
    )
    excerpt = render(diag).splitlines()[2:]
    assert excerpt == ["1 | a", "  | ^", "2 | b", "  | ^"]


def test_a_tab_is_one_column_so_the_caret_stays_under_its_character():
    diag = Diagnostic(code="T", message="m", source="\tx", spans=[Span(line=1, col=2)])
    assert render(diag).splitlines()[2:] == ["1 |  x", "  |  ^"]


def test_wide_characters_move_the_caret_by_two_cells():
    assert display_width("日本") == 4
    diag = Diagnostic(
        code="T", message="m", source="日本x", spans=[Span(line=1, col=3)]
    )
    assert render(diag).splitlines()[-1] == "  |     ^"


def test_a_long_source_line_is_clipped_around_the_caret():
    line = "x" * 200 + "!" + "y" * 200
    diag = Diagnostic(code="T", message="m", source=line, spans=[Span(line=1, col=201)])
    shown, caret = render(diag).splitlines()[2:]
    assert shown.startswith("1 |  ... ") and shown.endswith(" ...")
    assert caret.index("^") == shown.index("!")


def test_rule_notes_and_help_are_laid_out_in_order():
    diag = Diagnostic(
        code="T",
        message="m",
        notes=[Note("note", "context"), Note("rule", "The rule.")],
        suggestions=[Suggestion("do this")],
    )
    assert render(diag) == "\n".join(
        ["m", "", "  The rule.", "", "  note: context", "  help: do this"]
    )


def test_a_long_suggestion_keeps_its_replacement_on_a_line_of_its_own():
    diag = Diagnostic(
        code="T",
        message="m",
        suggestions=[Suggestion("give it a value, e.g.", "-d '" + "a" * 80 + "'")],
    )
    lines = render(diag).splitlines()
    assert lines[-2] == "  help: give it a value, e.g."
    assert lines[-1] == " " * 8 + "-d '" + "a" * 80 + "'"


def test_wrap_bounds_prose_even_around_an_unbreakable_token():
    lines = wrap("word " * 30 + "x" * 200)
    assert all(len(line) <= WIDTH + len(CLIP_MARK) for line in lines)
    assert lines[-1].endswith(CLIP_MARK)
    assert all(line.startswith("  ") for line in lines)


def test_header_is_clipped():
    header = render(Diagnostic(code="T", message="k" * 1000, file="f"))
    assert len(header) == HEADER_MAX + len(CLIP_MARK)
    assert header.endswith(CLIP_MARK)
