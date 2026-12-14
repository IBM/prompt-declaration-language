"""How the schema error analyzer picks the branch of a union a mapping meant.

Blocks are checked against the branch PDL's own discriminator selects, through
a hand-written tag -> `$def` table. The table is the one thing in the analyzer
that can drift away from `pdl_ast` without anything failing, so it is pinned
here against the generated schema. A failure in the first group of tests means
a block kind, a model platform, a code language or a block-selecting field was
added to `pdl_ast` and the analyzer does not know about it.
"""

import json
from pathlib import Path

import pytest

import pdl.pdl
from pdl.pdl_ast import (  # noqa: PLC2701
    _BLOCK_KIND_OF_FIELD,
    BlockKind,
    _block_tag,
    _code_block_tag,
    _model_block_tag,
    empty_block_location,
)
from pdl.pdl_schema_error_analyzer import (
    BLOCK_KIND_FIELDS,
    BLOCK_TAG_DEFS,
    CODE_TAG_DEFS,
    DISCRIMINATED_UNIONS,
    MODEL_TAG_DEFS,
    analyze_errors,
    block_fields_by_kind,
    discriminated_union,
    kind_fields,
    near_miss_pool,
)

DEFS = json.loads(
    (Path(pdl.pdl.__file__).parent / "pdl-schema.json").read_text(encoding="utf-8")
)["$defs"]

TABLES = {
    "BlockType": BLOCK_TAG_DEFS,
    "ModelBlockType": MODEL_TAG_DEFS,
    "CodeBlockType": CODE_TAG_DEFS,
}


def block_errors(data) -> list[str]:
    return analyze_errors(DEFS, DEFS["BlockType"], data, empty_block_location)


# --------------------------------------------------------------------------
# The tables agree with the schema
# --------------------------------------------------------------------------


@pytest.mark.parametrize("union", sorted(TABLES))
def test_table_matches_the_union_exactly(union):
    """Same members, same order, as the `oneOf` the schema generates."""
    refs = [item["$ref"].split("/")[-1] for item in DEFS[union]["oneOf"]]
    assert list(TABLES[union].values()) == refs


@pytest.mark.parametrize("union", sorted(TABLES))
def test_tags_are_plain_strings(union):
    """The tag is looked up only after an `isinstance(tag, str)` guard, which
    works only if every table key really is a string."""
    for tag in TABLES[union]:
        assert isinstance(tag, str)


def test_every_union_in_the_dispatch_is_recognised_by_identity():
    """`discriminated_union` matches on `is`, which holds only because
    `analyze_errors` hands `defs[name]` straight on and never copies it."""
    for union in DISCRIMINATED_UNIONS:
        assert discriminated_union(DEFS, DEFS[union.name]) is union
    assert discriminated_union(DEFS, DEFS["ContributeElement"]) is None
    assert discriminated_union(DEFS, dict(DEFS["BlockType"])) is None


def test_named_tags_are_table_entries():
    """The rule paragraph may leave a tag out -- `args` is not a language -- but
    it may never name one the union does not have."""
    for union in DISCRIMINATED_UNIONS:
        assert set(union.named) <= set(union.table)


def test_every_selector_field_reaches_a_table_entry():
    for field, _ in _BLOCK_KIND_OF_FIELD:
        tag = _block_tag({field: "x"})
        assert tag in BLOCK_TAG_DEFS, f"`{field}:` selects {tag!r}, which has no $def"


def test_block_kind_fields_cover_pdl_ast():
    """Every field that selects a kind is a near-miss candidate, except
    `program`, which selects the error block the interpreter builds and nobody
    writes by hand."""
    expected = {field for field, _ in _BLOCK_KIND_OF_FIELD} - {"program"}
    assert set(BLOCK_KIND_FIELDS) == expected
    assert len(BLOCK_KIND_FIELDS) == len(set(BLOCK_KIND_FIELDS))


def test_near_miss_pool_is_ordered_and_excludes_bookkeeping():
    pool = near_miss_pool(DEFS)
    assert pool == sorted(pool)
    assert not [name for name in pool if name.startswith("pdl__")]
    assert "kind" not in pool, "written by the dumper, not by hand"
    assert "description" in pool and "text" in pool


def test_block_fields_by_kind_names_the_owning_kinds():
    fields = block_fields_by_kind(DEFS)
    assert fields["input"] == ["model"]
    assert "description" not in fields, "every block takes it"
    assert "model" not in fields, "it selects a kind; the near miss covers it"


# --------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------


def test_empty_tag_is_not_a_no_match_signal():
    """`_block_tag` gives the same answer for a mapping that is not a block and
    for one that is a perfectly good empty block, so the keys decide."""
    assert _block_tag({"foo": "bar"}) is BlockKind.EMPTY
    assert _block_tag({"description": "d"}) is BlockKind.EMPTY
    assert block_errors({"description": "d"}) == []
    [error] = block_errors({"foo": "bar"})
    assert error.startswith("line 0 - Field not allowed: foo\n")


@pytest.mark.parametrize(
    "data,headline",
    [
        ({"kind": "totally-made-up"}, "`totally-made-up` is not a kind of PDL block"),
        ({"kind": 5}, "`5` is not a kind of PDL block"),
        ({"kind": ["a"]}, '`["a"]` is not a kind of PDL block'),
        ({"kind": {"a": 1}}, '`{"a": 1}` is not a kind of PDL block'),
        ({"code": "x", "lang": "ruby"}, "`ruby` is not a language PDL can run"),
        ({"code": "x", "lang": ["a"]}, '`["a"]` is not a language PDL can run'),
        (
            {"model": "m", "platform": "bedrock"},
            "`bedrock` is not a model platform PDL knows",
        ),
        (
            {"model": "m", "platform": {"a": 1}},
            '`{"a": 1}` is not a model platform PDL knows',
        ),
    ],
)
def test_unknown_tags_are_reported_not_raised(data, headline):
    """The tag is whatever the user typed, so a lookup with no miss branch would
    be a `KeyError` out of the error reporter itself."""
    [error] = block_errors(data)
    assert error.startswith("line 0 - " + headline + "\n")


def test_unknown_tags_get_a_near_miss():
    [error] = block_errors({"code": "x", "lang": "pyton"})
    assert error.endswith("help: did you mean `lang: python`?")
    assert _code_block_tag({"code": "x", "lang": "RUBY"}) == "ruby"
    assert _model_block_tag({"model": "m", "platform": "BEDROCK"}) == "bedrock"


def test_a_mapping_under_text_is_checked_as_a_block():
    """`text:` is `BlockType | list[BlockType]`, written inline; a mapping there
    can only have been meant as the block."""
    [error] = block_errors({"text": {"foo": 1}})
    assert error.startswith("line 0 - Field not allowed: foo\n  in text.foo\n")
    assert error.endswith("data: {foo: 1}")


def test_the_discriminator_decides_not_a_field_count():
    """`content:` is the message block's field; on a text block it is the one
    unexpected key, not `text:`."""
    assert block_errors({"text": "a", "content": 1}) == [
        "line 0 - Field not allowed: content\n  in content"
    ]


def test_join_is_checked_against_the_branch_its_as_selects():
    data = {"repeat": "a", "for": {"i": [1]}, "join": {"as": "array", "with": ","}}
    assert block_errors(data) == ["line 0 - Field not allowed: with\n  in join.with"]


def test_join_with_an_unknown_as():
    data = {"repeat": "a", "for": {"i": [1]}, "join": {"as": "arrray"}}
    [error] = block_errors(data)
    assert error.startswith("line 0 - `arrray` is not a valid value for `as:`\n")
    assert "`as:` accepts `text`, `array`, `object`, `lastOf` or `reduce`." in error
    assert error.endswith("help: did you mean `as: array`?")


def test_contribute_targets_written_as_keys():
    [error] = block_errors({"text": "a", "contribute": [{"result": 1}]})
    assert "`result` is written as a mapping key, but it takes no value" in error
    assert error.endswith("help: write `- result` as an item of the list.")


def test_a_correct_contribute_mapping_is_not_reported():
    """`{context: {value: x}}` is a valid entry; a fault elsewhere in the
    program must not drag it into the report."""
    data = {"text": "a", "contribute": [{"context": {"value": 1}}], "bogus": 1}
    assert block_errors(data) == ["line 0 - Field not allowed: bogus\n  in bogus"]


def test_unknown_keys_are_reported_in_document_order():
    errors = block_errors({"text": "a", "zz": 1, "aa": 2, "mm": 3})
    assert [e.split(": ", 1)[1].split("\n")[0] for e in errors] == ["zz", "aa", "mm"]


# --------------------------------------------------------------------------
# Near misses stay silent when they would be wrong
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data,suggestion",
    [
        ({"model": "m", "parameterss": {}}, "parameters"),
        ({"descrption": "d", "text": "a"}, "description"),
        ({"code": "x", "lans": "python"}, "lang"),
    ],
)
def test_a_near_miss_is_offered(data, suggestion):
    [error] = block_errors(data)
    written = next(key for key in data if key not in ("model", "text", "code"))
    assert error.endswith(
        f"help: did you mean `{suggestion}:` instead of `{written}:`?"
    )


@pytest.mark.parametrize(
    "data",
    [
        # A real PDL field on a block that does not take it is not a typo.
        {"text": "a", "content": 1},
        # `pdl__result` is written by the dumper, never a correction.
        {"text": "a", "result": 1},
        # `parser:` has no tag, so its branch is chosen by counting shared
        # field names, and a correction drawn from a guess is not offered.
        {"text": "a", "parser": {"regex": "x", "specc": {}}},
    ],
)
def test_no_near_miss_where_it_would_be_a_guess(data):
    for error in block_errors(data):
        assert "help:" not in error, error


# --------------------------------------------------------------------------
# A mapping that names no kind of block
# --------------------------------------------------------------------------


def test_a_key_that_names_nothing_offers_a_data_block():
    """No key looks like part of a block, so the mapping was probably meant as
    a value; the rewrite is offered once, under the first key."""
    first, second = block_errors({"text": [{"foo": 1, "bar": 2}]})
    assert first.startswith("line 0 - Field not allowed: foo\n  in text[0].foo\n")
    assert first.endswith("- data: {foo: 1, bar: 2}")
    assert second == "line 0 - Field not allowed: bar\n  in text[0].bar"


def test_a_key_of_another_block_kind_is_not_reported_as_not_allowed():
    """`input:` is a correct field of model blocks. What is missing is `model:`."""
    assert block_errors({"text": [{"input": "hello"}]}) == [
        "line 0 - Missing required field: model\n  in text[0]"
        "\n\n  note: `input` is a field of `model` blocks."
    ]


def test_a_near_miss_of_the_kind_accounts_for_the_other_keys():
    """`modle:` is the error; `input:` beside it is right and goes unmentioned."""
    assert block_errors({"text": [{"modle": "m", "input": "hello"}]}) == [
        "line 0 - Field not allowed: modle\n  in text[0].modle"
        "\n\n  help: did you mean `model:` instead of `modle:`?"
    ]


def test_an_unknown_key_beside_a_known_one_still_reports_the_missing_kind():
    missing, unknown = block_errors({"text": [{"foo": 1, "input": "x"}]})
    assert missing.startswith("line 0 - Missing required field: model\n")
    assert unknown == "line 0 - Field not allowed: foo\n  in text[0].foo"


def test_keys_of_different_kinds_name_every_candidate():
    [error] = block_errors({"text": [{"input": "x", "maxIterations": 3}]})
    assert error.startswith("line 0 - Missing required field: model, repeat or map\n")
    assert "note: `maxIterations` is a field of `repeat` or `map` blocks." in error


def test_the_kind_field_of_message_blocks_is_content():
    assert kind_fields()["message"] == "content"
    assert set(kind_fields().values()) <= set(BLOCK_KIND_FIELDS)
