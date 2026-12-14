from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

# `_block_tag`, `_code_block_tag`, `_model_block_tag` and `_BLOCK_KIND_OF_FIELD`
# are underscore-private to `pdl_ast` because nothing outside the union
# definitions had a use for them. The analyzer has one: it answers "which
# branch did the user mean?" with the same discriminator pydantic uses, rather
# than with a second, weaker guess of its own.
from .pdl_ast import (  # noqa: PLC2701
    _BLOCK_KIND_OF_FIELD,
    ARGS_TAG,
    EXPRESSION_TAG,
    BlockKind,
    PdlLocationType,
    _block_tag,
    _code_block_tag,
    _model_block_tag,
)
from .pdl_diagnostics import (
    bare_contribute_target_diagnostic,
    field_not_allowed_diagnostic,
    list_expected_diagnostic,
    list_length_diagnostic,
    mapping_expected_diagnostic,
    no_block_kind_diagnostics,
    scalar_value_diagnostic,
    single_value_diagnostic,
    unknown_tag_diagnostic,
    wrong_type_diagnostic,
    yaml_value,
)
from .pdl_location_utils import append, located_message
from .pdl_schema_utils import convert_to_json_type, json_types_convert


def is_base_type(schema):
    if "type" in schema:
        the_type = schema["type"]
        if the_type in set(
            [
                "null",
                "string",
                "boolean",
                "integer",
                "number",
                "str",
                "bool",
                "int",
                "float",
            ]
        ):
            return True
    if "enum" in schema:
        return True
    if "const" in schema:
        # A one-value enum, the way pydantic spells a `Literal`. Without this,
        # `lang: ruby` checked against a branch whose `lang` is `{"const":
        # "python", "type": "string"}` passed, because it is a string.
        return True
    return False


def is_array(schema):
    """Whether `schema` describes a list, with or without a written `type`.

    A tuple schema (`prefixItems`) is an array schema whether or not the
    generator wrote the keyword; a hand-written `spec:` may leave it out.
    """
    if "type" in schema:
        return schema["type"] == "array"
    return "prefixItems" in schema


def is_object(schema):
    if "type" in schema:
        return schema["type"] == "object"
    return False


def alternatives(schema):
    """Members of a union schema, spelled either `anyOf` or `oneOf`."""
    return schema.get("anyOf", schema.get("oneOf"))


def is_any_of(schema):
    return alternatives(schema) is not None


def nullable(schema):
    for item in alternatives(schema) or []:
        if "type" in item and item["type"] == "null":
            return True
    return False


def get_non_null_type(schema):
    items = alternatives(schema)
    if items is not None and len(items) == 2:
        for item in items:
            if "type" not in item or "type" in item and item["type"] != "null":
                return item
    return None


def object_alternatives(defs, schema, seen=None):
    """Members of a union schema, following `$ref`s and unions nested in them.

    `BlockType` is a union whose `model` and `code` members are themselves
    unions, so the alternatives a block can be reported against are not all at
    the same level.
    """
    seen = set() if seen is None else seen
    for item in alternatives(schema) or []:
        if "$ref" in item:
            ref_string = item["$ref"].split("/")[2]
            if ref_string in seen:
                continue
            seen.add(ref_string)
            item = defs[ref_string]
        if is_any_of(item):
            yield from object_alternatives(defs, item, seen)
        else:
            yield item


def match(ref_type, data):
    all_fields = ref_type.get("properties", {}).keys()
    intersection = list(set(data.keys()) & set(all_fields))
    return len(intersection)


# --------------------------------------------------------------------------
# Discriminated unions
#
# A mapping in a union used to be checked against whichever member shared the
# most field names with it. That says nothing when the count is zero -- the
# whole union was printed back as a wall of `$ref`s -- and something false when
# the count ties or is beaten by a shared field: `text:` beside a stray
# `content:` was checked as a message block and told `text` is not allowed.
# PDL already discriminates its block unions for pydantic, so the analyzer asks
# the same discriminator and reports against the branch pydantic validated.
# --------------------------------------------------------------------------

BLOCK_KIND_FIELDS: tuple[str, ...] = tuple(
    # `program` selects `ErrorBlock`, which the interpreter builds around a
    # failed block and nobody writes by hand.
    field
    for field, _ in _BLOCK_KIND_OF_FIELD
    if field != "program"
)
"""The fields that name a kind of block."""


BLOCK_TAG_DEFS: dict[str, str] = {
    EXPRESSION_TAG: "ExpressionBlock",
    BlockKind.FUNCTION: "FunctionBlock",
    BlockKind.CALL: "CallBlock",
    BlockKind.MODEL: "ModelBlockType",
    BlockKind.CODE: "CodeBlockType",
    BlockKind.GET: "GetBlock",
    BlockKind.DATA: "DataBlock",
    BlockKind.MESSAGE: "MessageBlock",
    BlockKind.READ: "ReadBlock",
    BlockKind.FACTOR: "FactorBlock",
    BlockKind.AGGREGATOR: "AggregatorBlock",
    BlockKind.ERROR: "ErrorBlock",
    BlockKind.EMPTY: "EmptyBlock",
    BlockKind.SEQUENCE: "SequenceBlock",
    BlockKind.TEXT: "TextBlock",
    BlockKind.LASTOF: "LastOfBlock",
    BlockKind.ARRAY: "ArrayBlock",
    BlockKind.OBJECT: "ObjectBlock",
    BlockKind.IF: "IfBlock",
    BlockKind.MATCH: "MatchBlock",
    BlockKind.REPEAT: "RepeatBlock",
    BlockKind.MAP: "MapBlock",
    BlockKind.INCLUDE: "IncludeBlock",
    BlockKind.IMPORT: "ImportBlock",
}
"""`_block_tag`'s answer to the `$def` it selects, in `BlockType`'s `oneOf` order.

The one hand-written table in this file and the one thing that can silently
rot, so `tests/test_schema_unions.py` pins it against `pdl-schema.json`.
"""

MODEL_TAG_DEFS: dict[str, str] = {
    "litellm": "LitellmModelBlock",
    "granite-io": "GraniteioModelBlock",
    "openai": "OpenaiModelBlock",
}

CODE_TAG_DEFS: dict[str, str] = {
    "python": "PythonCodeBlock",
    "ipython": "IPythonCodeBlock",
    "jinja": "JinjaCodeBlock",
    "pdl": "PdlCodeBlock",
    "command": "CommandCodeBlock",
    ARGS_TAG: "ArgsBlock",
}


@dataclass(frozen=True)
class DiscriminatedUnion:
    """One union PDL already discriminates, and what to say when nothing matches."""

    name: str
    tag_of: Callable[[Any], Any]
    table: Mapping[str, str]
    tag_key: str
    """The field the tag is read from when it is not one PDL knows. A miss is
    only reachable through an explicit value there, so the caret has somewhere
    to land."""
    headline: str
    rule: str
    named: tuple[str, ...]
    """The tags the rule spells out, which is not always every key of `table`:
    `args` is a `CodeBlockType` branch and is not a language."""


DISCRIMINATED_UNIONS: tuple[DiscriminatedUnion, ...] = (
    DiscriminatedUnion(
        name="BlockType",
        tag_of=_block_tag,
        table=BLOCK_TAG_DEFS,
        tag_key="kind",
        headline="`{value}` is not a kind of PDL block",
        rule=(
            "An explicit `kind:` names the sort of block PDL should read this "
            "as. PDL's kinds are {names}."
        ),
        named=tuple(
            tag
            for tag in BLOCK_TAG_DEFS
            if tag not in (EXPRESSION_TAG, BlockKind.ERROR)
        ),
    ),
    DiscriminatedUnion(
        name="ModelBlockType",
        tag_of=_model_block_tag,
        table=MODEL_TAG_DEFS,
        tag_key="platform",
        headline="`{value}` is not a model platform PDL knows",
        rule=(
            "The `platform:` of a `model:` block chooses how PDL calls the "
            "model. PDL knows {names}."
        ),
        named=tuple(MODEL_TAG_DEFS),
    ),
    DiscriminatedUnion(
        name="CodeBlockType",
        tag_of=_code_block_tag,
        table=CODE_TAG_DEFS,
        tag_key="lang",
        headline="`{value}` is not a language PDL can run",
        rule=(
            "The `lang:` of a `code:` block chooses the interpreter. PDL runs "
            "{names}."
        ),
        named=tuple(tag for tag in CODE_TAG_DEFS if tag != ARGS_TAG),
    ),
)


def discriminated_union(defs, schema) -> DiscriminatedUnion | None:
    """The union `schema` *is*, recognised by identity on the `$defs` entry.

    Identity rather than equality, and it holds because `analyze_errors` follows
    a `$ref` by handing `defs[name]` straight on and never copies. Any other
    union -- `ContributeElement`, or a user's own `spec:` -- fails the test and
    takes the field-matching path.
    """
    for union in DISCRIMINATED_UNIONS:
        if schema is defs.get(union.name):
            return union
    return None


def can_hold_a_mapping(item) -> bool:
    """Whether a union member could accept a mapping at all.

    Only a declared scalar or array `type` rules it out. Anything else -- an
    object, a `$ref`, the empty schema -- might.
    """
    return "$ref" in item or item.get("type") in (None, "object")


def deferred_union(defs, schema) -> DiscriminatedUnion | None:
    """The discriminated union a *containing* union defers a mapping to.

    `text:` is `BlockOrBlocksType` -- `anyOf[BlockType, array of BlockType]` --
    written inline in the property rather than as a `$def` of its own, so the
    identity test does not see it. A mapping there can only have been meant as
    the block, so the discriminator gives the same answer by the same route.

    Both conditions matter: exactly one member may be a discriminated union,
    and no other member may be able to hold a mapping.
    """
    found: list[DiscriminatedUnion] = []
    others = []
    for item in alternatives(schema) or []:
        union = None
        if "$ref" in item:
            target = defs.get(item["$ref"].split("/")[2])
            union = None if target is None else discriminated_union(defs, target)
        if union is not None:
            if union not in found:
                found.append(union)
        else:
            others.append(item)
    if len(found) != 1 or any(can_hold_a_mapping(item) for item in others):
        return None
    return found[0]


def empty_block_fields(defs) -> Sequence[str]:
    """The fields every block shares, read from the schema and never hardcoded."""
    return list(defs.get("EmptyBlock", {}).get("properties", {}))


def kind_fields() -> dict[str, str]:
    """Each kind of block, mapped to the first field that selects it.

    `model` for model blocks, though `platform` and `processor` select them
    too; `content` for message blocks, whose kind is not named after a field.
    """
    out: dict[str, str] = {}
    for field, kind in _BLOCK_KIND_OF_FIELD:
        if field in BLOCK_KIND_FIELDS:
            out.setdefault(str(kind), field)
    return out


def block_fields_by_kind(defs) -> dict[str, list[str]]:
    """Every field some block accepts, mapped to the kinds that accept it.

    Feeds the note under E-SCHEMA-007, so that `input:` beside a misspelt
    `model:` is reported as the model block's field rather than as a name no
    block takes. Fields every block shares and the fields that select a kind are
    left out: the first are never the missing piece and the second are what the
    near-miss suggestion is for.
    """
    common = set(empty_block_fields(defs)) | set(BLOCK_KIND_FIELDS)
    out: dict[str, list[str]] = {}
    for item in object_alternatives(defs, defs.get("BlockType", {})):
        properties = item.get("properties") or {}
        kind = properties.get("kind", {}).get("const")
        if not isinstance(kind, str):
            continue
        for name in properties:
            if name in common or name.startswith("pdl__") or name == "kind":
                continue
            kinds = out.setdefault(name, [])
            if kind not in kinds:
                kinds.append(kind)
    return out


def near_miss_pool(defs) -> list[str]:
    """Field names a key that names no block is compared against.

    The fields that select a kind plus the ones every block accepts, minus
    PDL's own bookkeeping (`pdl__*`) and `kind`, which the dumper writes and a
    user does not. Sorted because `difflib` ties are broken by position and a
    diagnostic may not depend on `PYTHONHASHSEED`.
    """
    common = [
        field
        for field in empty_block_fields(defs)
        if not field.startswith("pdl__") and field != "kind"
    ]
    return sorted(set(BLOCK_KIND_FIELDS) | set(common))


def _correction_pool(
    defs, all_fields: Sequence[str], written: str, guessed: bool
) -> list[str]:
    """The field names `written` may be offered as a misspelling of, or `[]`.

    The candidates are the properties of **the schema being checked**, which is
    what makes a suggestion worth anything: `parameters` is a field of model
    blocks, so testing `parameterss` against a text block answers nothing. It is
    also why the guards below exist, each of which turns a confident wrong
    answer into silence.

    **A guessed branch suggests nothing.** Blocks and `join:` select their
    branch by a tag, so the properties are the ones the key is really read
    against. Other unions -- `parser:`, a `spec:` type -- are answered by the
    member sharing the most field names with the data, which can be a tie
    broken by document order. A correction to a field of a branch the user did
    not mean would still not be allowed where they wrote it.

    **A name PDL knows is not a misspelling.** `content:` is a real PDL field,
    just not one a text block takes, and it is within `difflib`'s reach of
    `context:`. Telling that user they meant a different word is worse than the
    message alone.

    **`pdl__*` is not a correction.** Those are the fields the dumper writes
    into a trace; `result:` is one edit away from `pdl__result`.

    The result keeps the schema's own property order, never a set.
    """
    if guessed:
        return []
    if written in near_miss_pool(defs):
        return []
    return [name for name in all_fields if not name.startswith("pdl__")]


def const_tagged_branch(defs, schema, data: dict):
    """Pick a union member by the one `const` field every member declares.

    `JoinType` is `JoinText | JoinArray | JoinObject | ...`, each telling itself
    apart by `as:` -- a `Literal`, rendered as a `const`. Counting shared field
    names cannot see that: `join: {as: array, with: ","}` shares more names with
    `JoinText` than with `JoinArray`, and the reply blamed `as:`, the field the
    user had right. The tag decides here, as `kind` does for blocks.

    Returns `(tag_key, branch, accepted)`, with `branch` None when the tag's
    value is none of the accepted ones; or None when the union is not of this
    shape or the data does not write the tag.
    """
    items = list(object_alternatives(defs, schema))
    if not items or not all(is_object(item) for item in items):
        return None
    tag_key = None
    table: dict[Any, Any] = {}
    for item in items:
        consts = {
            key: value["const"]
            for key, value in (item.get("properties") or {}).items()
            if isinstance(value, dict) and "const" in value
        }
        if len(consts) != 1:
            return None
        ((key, value),) = consts.items()
        if tag_key is None:
            tag_key = key
        elif key != tag_key:
            return None
        table[value] = item
    if tag_key is None or tag_key not in data:
        return None
    written = data[tag_key]
    branch = table.get(written) if isinstance(written, str) else None
    return tag_key, branch, list(table)


def analyze_discriminated(
    defs,
    union: DiscriminatedUnion,
    data: dict,
    loc: PdlLocationType,
    *,
    guessed: bool = False,
) -> list[str]:
    """Validate `data` against the one branch its discriminator selects.

    Three outcomes, and the middle one is the trap. `_block_tag` answers
    `BlockKind.EMPTY` both for `{"foo": "bar"}`, which is not a block, and for
    `{"description": "d"}`, which is a perfectly good one, so the tag cannot be
    read as "nothing matched". The keys can: `_BLOCK_KIND_OF_FIELD` holds
    exactly the fields that select a non-empty kind and `EmptyBlock` holds
    exactly the fields every block shares, so a key in neither names nothing at
    all.
    """
    tag = union.tag_of(data)
    if union.name == "BlockType" and tag == BlockKind.EMPTY:
        recognised = empty_block_fields(defs)
        unrecognised = [key for key in data if key not in recognised]
        if unrecognised:
            kept = {key: value for key, value in data.items() if key in recognised}
            return _no_block_messages(defs, data, unrecognised, loc) + analyze_errors(
                defs, defs["EmptyBlock"], kept, loc, guessed=guessed
            )
        return analyze_errors(defs, defs["EmptyBlock"], data, loc, guessed=guessed)

    ref_string = union.table.get(tag) if isinstance(tag, str) else None
    if ref_string is None:
        return [_unknown_tag_message(union, data, loc)]
    return analyze_errors(defs, defs[ref_string], data, loc, guessed=guessed)


def _no_block_messages(defs, data, unrecognised, loc: PdlLocationType) -> list[str]:
    """E-SCHEMA-007: each key of a mapping that names no kind of block."""
    diags = no_block_kind_diagnostics(
        value=data,
        unrecognised=unrecognised,
        near_miss_pool=near_miss_pool(defs),
        known_fields=block_fields_by_kind(defs),
        kind_fields=kind_fields(),
        in_list=bool(loc.path) and loc.path[-1].startswith("["),
    )
    return [
        located_message(loc if key is None else append(loc, key), diag.text)
        for key, diag in diags
    ]


def _unknown_tag_message(
    union: DiscriminatedUnion, data: dict, loc: PdlLocationType
) -> str:
    """The miss branch of a tag lookup.

    Not decoration: `_block_tag` returns `v.get("kind")` verbatim, so without
    this a program saying `kind: totally-made-up` would raise `KeyError` out of
    the error reporter itself.
    """
    key_loc = append(loc, union.tag_key)
    diag = unknown_tag_diagnostic(
        written=data.get(union.tag_key),
        key=union.tag_key,
        headline=union.headline,
        rule=union.rule,
        known=union.named,
    )
    return located_message(key_loc, diag.text)


def _unknown_const_tag_message(
    tag_key: str, accepted: list, data: dict, loc: PdlLocationType
) -> str:
    """`join: {as: arrray}`: a tag that selects none of its union's members."""
    key_loc = append(loc, tag_key)
    diag = scalar_value_diagnostic(
        value=data[tag_key],
        field_name=tag_key,
        accepted=accepted,
    )
    return located_message(key_loc, diag.text)


def _bare_contribute_targets(defs, schema, data: dict, loc: PdlLocationType):
    """The keys of a `contribute` entry that are targets with no proper value.

    `contribute: [{result: 1}]`: `result` is one of the bare targets, written
    as a mapping key. A key is reported only when its value is not the
    `{value: ...}` a mapping entry takes, because `{context: {value: x}}` is a
    correct entry and must not be reported because a sibling is wrong.
    """
    if schema is not defs.get("ContributeElement"):
        return []
    targets = list(defs.get("ContributeTarget", {}).get("enum", []))
    value_schema = defs.get("ContributeValue", {})
    return [
        key
        for key in data
        if key in targets
        and analyze_errors(defs, value_schema, data[key], append(loc, key))
    ]


def _open_mapping_member(defs, schema):
    """The union member that takes a mapping with keys of the user's choosing."""
    for item in object_alternatives(defs, schema):
        if (
            is_object(item)
            and not item.get("properties")
            and isinstance(item.get("additionalProperties"), dict)
        ):
            return item
    return None


# --------------------------------------------------------------------------
# Shapes and types
# --------------------------------------------------------------------------


def is_of_type(the_type, data) -> bool:
    """Whether `data` is of a JSON Schema base type, as pydantic reads it.

    JSON Schema's `number` admits an integer, and pydantic coerces one to the
    other, so `jitter: [1, 2]` must not be told its items are not numbers.
    `bool` stays excluded: YAML does not make a boolean a number.
    """
    if the_type is None:
        return data is None
    if the_type is float:
        return isinstance(data, (int, float)) and not isinstance(data, bool)
    return isinstance(data, the_type)


def admits_anything(schema) -> bool:
    """Whether a union has the empty schema -- `Any` -- among its members.

    `ExpressionType[Any]` renders as `anyOf[LocalizedExpression, {}, string]`,
    and `{}` accepts every value, so nothing written there can be wrong.
    """
    return any(item == {} for item in alternatives(schema) or [])


LOWERCASED_FIELDS = frozenset({"parser", "mode", "lang"})
"""Fields PDL lower-cases before validating them (`BeforeValidator(_ensure_lower)`).

`parser: JSON` and `lang: PYTHON` are accepted, which JSON Schema cannot say,
so the schema's `enum` and `const` read stricter than the validator. Not every
enum: `platform:` and `contribute:` have no such validator.
"""


def as_validated(data, loc: PdlLocationType):
    """`data` as pydantic will have seen it, for the fields PDL normalises."""
    if isinstance(data, str) and loc.path and loc.path[-1] in LOWERCASED_FIELDS:
        return data.lower()
    return data


def _field_name(loc: PdlLocationType) -> str | None:
    """The field a location is *inside*, or None for a list item or the root."""
    if not loc.path:
        return None
    last = loc.path[-1]
    return None if last.startswith("[") else last


def _writable_field(loc: PdlLocationType, subject: str) -> str | None:
    """The field name, when the value at `loc` is one the user wrote.

    With a `subject`, the value was produced by the program and the location is
    the `spec:` that declared its type, so there is nothing to rewrite.
    """
    return None if subject else _field_name(loc)


_SHAPE_WORDS = {
    "array": "list",
    "object": "mapping",
    "number": "number",
    "integer": "integer",
    "string": "string",
    "boolean": "boolean",
}
"""JSON Schema's `type` in the words PDL's documentation uses. `null` is left
out: a field that takes null is one that may be left out."""


def admitted_shapes(defs, schema, seen=None) -> tuple[list[str], list[str]]:
    """The shapes a schema admits, in PDL's words, and the keys of its mapping.

    `LocalizedExpression` is skipped: it is the shape an expression takes after
    parsing, and the string beside it is how the user writes one. Keys are named
    only when exactly one mapping alternative has fixed keys, and few of them.
    """
    seen = set() if seen is None else seen
    words: list[str] = []
    keys: list[str] = []
    if not isinstance(schema, dict):
        return words, keys
    if "$ref" in schema:
        name = schema["$ref"].split("/")[2]
        if name.startswith("LocalizedExpression") or name in seen:
            return words, keys
        seen.add(name)
        return admitted_shapes(defs, defs.get(name, {}), seen)
    if is_any_of(schema):
        mappings = 0
        for item in alternatives(schema) or []:
            inner_words, inner_keys = admitted_shapes(defs, item, seen)
            words += [word for word in inner_words if word not in words]
            if "mapping" in inner_words:
                mappings += 1
                keys = inner_keys
        return words, keys if mappings == 1 else []
    declared = schema.get("type")
    if isinstance(declared, str) and declared in _SHAPE_WORDS:
        words.append(_SHAPE_WORDS[declared])
    if declared == "object":
        properties = [
            name
            for name in (schema.get("properties") or {})
            if not name.startswith("pdl__") and name != "kind"
        ]
        if schema.get("additionalProperties") is False and len(properties) <= 6:
            keys = properties
    return words, keys


def union_accepts(defs, schema) -> tuple[list[Any], list[str]]:
    """The values a union enumerates, and the keys of its one-key mappings."""
    accepted: list[Any] = []
    mapping_keys: list[str] = []
    for item in alternatives(schema) or []:
        for value in item.get("enum", []):
            if value not in accepted:
                accepted.append(value)
        if "const" in item and item["const"] not in accepted:
            accepted.append(item["const"])
        if "$ref" in item:
            ref_type = defs.get(item["$ref"].split("/")[2], {})
            required = ref_type.get("required") or []
            if len(required) == 1 and required[0] not in mapping_keys:
                mapping_keys.append(required[0])
    return accepted, mapping_keys


def scalar_matches(defs, item, data, loc) -> bool:
    """Whether a scalar satisfies one member of a union.

    Every constraint the member carries has to hold. A member carrying both a
    `type` and an `enum` -- `ParserType`'s first, `{"enum": ["json", ...],
    "type": "string"}` -- used to accept any string at all, so `parser: xml`
    produced no message.
    """
    if item == {}:
        return True
    if "$ref" in item:
        ref_type = defs[item["$ref"].split("/")[2]]
        return not analyze_errors(defs, ref_type, data, loc)
    constrained = False
    if "type" in item:
        constrained = True
        if item["type"] != convert_to_json_type(type(data)):
            return False
    if "enum" in item:
        constrained = True
        if as_validated(data, loc) not in item["enum"]:
            return False
    if "const" in item:
        constrained = True
        if as_validated(data, loc) != item["const"]:
            return False
    return constrained


def satisfies(defs, schema, data, loc: PdlLocationType) -> bool:
    """Whether `data` satisfies `schema`, before a rewrite of it is offered.

    An exception here only withholds a suggestion; letting it escape would be a
    crash inside the error reporter.
    """
    try:
        return not analyze_errors(defs, schema, data, loc)
    except (KeyError, IndexError, TypeError, RecursionError):  # pragma: no cover
        return False


def fold_entries(data) -> dict | None:
    """A list of single-entry mappings as the one mapping it was meant to be.

    `None` when folding would lose something: an item that is not a mapping, or
    a key written twice, where merging would drop one of the user's entries.
    """
    if not isinstance(data, list) or not data:
        return None
    folded: dict = {}
    for item in data:
        if not isinstance(item, dict):
            return None
        for key, value in item.items():
            if key in folded:
                return None
            folded[key] = value
    return folded


def wrong_type_message(defs, schema, data, loc: PdlLocationType, subject: str) -> str:
    words, keys = admitted_shapes(defs, schema)
    diag = wrong_type_diagnostic(
        field_name=_writable_field(loc, subject),
        subject=subject,
        value=data,
        expected=words,
        key_names=keys,
    )
    return located_message(loc, diag.text)


def enumerated_value_message(defs, schema, data, loc: PdlLocationType) -> str:
    """A value that is none of the ones an `enum` or `const` lists."""
    accepted = list(schema.get("enum") or [])
    if "const" in schema and schema["const"] not in accepted:
        accepted.append(schema["const"])
    diag = scalar_value_diagnostic(
        value=data, field_name=_field_name(loc), accepted=accepted
    )
    return located_message(loc, diag.text)


def scalar_union_message(defs, schema, data, loc: PdlLocationType, subject: str) -> str:
    """A scalar that matched no member of its union.

    The values the union enumerates are listed when there are some (`parser:
    xml`); otherwise the shapes it takes are named (`retry: three`).
    """
    accepted, mapping_keys = union_accepts(defs, schema)
    if not accepted:
        return wrong_type_message(defs, schema, data, loc, subject)
    diag = scalar_value_diagnostic(
        value=data,
        field_name=_field_name(loc),
        accepted=accepted,
        mapping_keys=mapping_keys,
    )
    return located_message(loc, diag.text)


def missing_field_message(missing: str, subject: str) -> str:
    """`Missing required field: return`, or, for a value the program produced, a
    sentence about that value: a call lacks an *argument*, not a field."""
    if not subject:
        return f"Missing required field: {missing}"
    verb = "lack" if subject.endswith("s") else "lacks"
    return f"{subject} {verb} the required `{missing}`"


def not_a_list_message(defs, schema, data, loc: PdlLocationType, subject: str) -> str:
    """A value where the schema wants a list of them. `contribute: result`."""
    field = _writable_field(loc, subject)
    wrapped = ""
    # Only a value short enough to quote: a block scalar under `contribute:` is
    # not a target the user meant to put in brackets.
    if field is not None and yaml_value(data) and satisfies(defs, schema, [data], loc):
        wrapped = yaml_value([data])
    diag = list_expected_diagnostic(
        field_name=field, subject=subject, value=data, wrapped=wrapped
    )
    return located_message(loc, diag.text)


def not_a_mapping_message(
    defs, schema, data, loc: PdlLocationType, subject: str
) -> str:
    """A list or a scalar where the schema wants a mapping. `defs:` as a list."""
    field = _writable_field(loc, subject)
    merged = ""
    folded = fold_entries(data) if field is not None else None
    if folded is not None and satisfies(defs, schema, folded, loc):
        merged = yaml_value(folded)
    diag = mapping_expected_diagnostic(
        field_name=field, subject=subject, value=data, merged=merged
    )
    return located_message(loc, diag.text)


def no_array_member_message(
    defs, schema, data, loc: PdlLocationType, subject: str
) -> str:
    """A list in a union with no list member. `fallback:` as a list of blocks."""
    union = discriminated_union(defs, schema)
    takes_a_block = union is not None and union.name == "BlockType"
    field = _writable_field(loc, subject)
    only = ""
    in_order = ""
    if field is None:
        pass
    elif len(data) == 1 and satisfies(defs, schema, data[0], loc):
        only = yaml_value(data[0])
    elif takes_a_block and len(data) > 1:
        sequence = {"text": data}
        if satisfies(defs, schema, sequence, loc):
            in_order = yaml_value(sequence)
    diag = single_value_diagnostic(
        field_name=field,
        subject=subject,
        value=data,
        takes_a_block=takes_a_block,
        only=only,
        in_order=in_order,
    )
    return located_message(loc, diag.text)


def list_length_message(defs, schema, data, loc: PdlLocationType, subject: str) -> str:
    """A list the schema fixes the length of. `retry: {jitter: [1, 2, 3]}`.

    This crashed the analyzer: the pair alternative of `jitter:` is a
    `prefixItems` tuple with no `items`, and every element was looked up in
    `schema["items"]`.
    """
    maximum = schema.get("maxItems")
    field = _writable_field(loc, subject)
    kept = ""
    if (
        field is not None
        and maximum is not None
        and len(data) > maximum
        and satisfies(defs, schema, data[:maximum], loc)
    ):
        kept = yaml_value(data[:maximum])
    diag = list_length_diagnostic(
        field_name=field,
        subject=subject,
        count=len(data),
        minimum=schema.get("minItems"),
        maximum=maximum,
        kept=kept,
    )
    return located_message(loc, diag.text)


def analyze_list(  # pylint: disable=too-many-arguments
    defs, schema, data, loc: PdlLocationType, subject: str, *, guessed: bool
) -> list[str]:
    """Every way a list fails an array schema: its length, then its elements.

    `prefixItems` types each position and `items` the rest; `items` is absent
    from a fixed-length tuple, and an absent `items` constrains nothing.
    """
    ret: list[str] = []
    prefix = schema.get("prefixItems") or []
    rest = schema.get("items")
    minimum = schema.get("minItems")
    maximum = schema.get("maxItems")
    if (minimum is not None and len(data) < minimum) or (
        maximum is not None and len(data) > maximum
    ):
        ret.append(list_length_message(defs, schema, data, loc, subject))
    for index, item in enumerate(data):
        item_schema = prefix[index] if index < len(prefix) else rest
        if not isinstance(item_schema, dict):
            # Absent, or `false`, which `maxItems` has already reported.
            continue
        newloc = append(loc, "[" + str(index) + "]")
        ret += analyze_errors(defs, item_schema, item, newloc, guessed=guessed)
    return ret


def analyze_errors(  # noqa: C901  # pylint: disable=too-many-return-statements,too-many-branches,too-many-arguments
    defs,
    schema,
    data,
    loc: PdlLocationType,
    *,
    subject: str = "",
    guessed: bool = False,
) -> list[str]:
    """Every way `data` fails `schema`, one independently-located message each.

    `subject` names what is being validated, for the callers where the field
    the location points at is not it: `pdl_schema_validator` checks a block's
    *result* against the type its `spec:` declared, with a location ending in
    `spec`. It travels only as far as the node it describes -- through a `$ref`,
    a nullable unwrap or a union branch -- and not into properties or items,
    where the field name is the right subject again.

    `guessed` records that `schema` was **chosen** for this data by counting
    shared field names rather than determined by a tag -- see
    `_correction_pool`. It propagates all the way down: a property's schema is
    read out of the guessed branch's `properties`, so everything below a guess
    is equally a guess.

    Keys are reported in document order, never a set's: a reader fixing them
    top to bottom should not be sent bouncing around the file, and the order
    should not change with `PYTHONHASHSEED`.
    """
    ret = []
    if schema == {}:
        return []  # anything matches type Any

    if is_base_type(schema):
        the_type = json_types_convert.get(schema.get("type"))
        if "type" in schema and not is_of_type(the_type, data):
            ret.append(wrong_type_message(defs, schema, data, loc, subject))
        elif "enum" in schema and as_validated(data, loc) not in schema["enum"]:
            ret.append(enumerated_value_message(defs, schema, data, loc))
        elif "const" in schema and as_validated(data, loc) != schema["const"]:
            ret.append(enumerated_value_message(defs, schema, data, loc))

    elif "$ref" in schema:
        ref_string = schema["$ref"].split("/")[2]
        ref_type = defs[ref_string]
        ret += analyze_errors(
            defs, ref_type, data, loc, subject=subject, guessed=guessed
        )

    elif is_array(schema):
        if not isinstance(data, list):
            ret.append(not_a_list_message(defs, schema, data, loc, subject))
        else:
            ret += analyze_list(defs, schema, data, loc, subject, guessed=guessed)

    elif is_object(schema):
        if not isinstance(data, dict):
            ret.append(not_a_mapping_message(defs, schema, data, loc, subject))
        else:
            if "required" in schema.keys():
                required_fields = schema["required"]
                for missing in [f for f in required_fields if f not in data]:
                    ret.append(
                        located_message(
                            loc,
                            missing_field_message(missing, subject),
                            has_body=False,
                        )
                    )
            if "properties" in schema.keys():
                all_fields = list(schema["properties"].keys())
                extras = [key for key in data if key not in all_fields]
                if (
                    "additionalProperties" in schema
                    and schema["additionalProperties"] is False
                ):
                    for field in extras:
                        nloc = append(loc, field)
                        diag = field_not_allowed_diagnostic(
                            written=field,
                            candidates=_correction_pool(
                                defs, all_fields, field, guessed
                            ),
                        )
                        ret.append(located_message(nloc, diag.text))

                valid_fields = [key for key in data if key in all_fields]
                for field in valid_fields:
                    newloc = append(loc, field)
                    ret += analyze_errors(
                        defs,
                        schema["properties"][field],
                        data[field],
                        newloc,
                        guessed=guessed,
                    )
            if "additionalProperties" in schema.keys() and not isinstance(
                schema["additionalProperties"], bool
            ):
                for key, value in data.items():
                    nloc = append(loc, key)
                    ret += analyze_errors(
                        defs,
                        schema["additionalProperties"],
                        value,
                        nloc,
                        guessed=guessed,
                    )

    elif is_any_of(schema):
        schema_alternatives = alternatives(schema)
        if admits_anything(schema):
            pass  # a member accepts every value, so nothing here can be wrong

        elif len(schema_alternatives) == 2 and nullable(schema):
            ret += analyze_errors(
                defs,
                get_non_null_type(schema),
                data,
                loc,
                subject=subject,
                guessed=guessed,
            )

        elif not isinstance(data, dict) and not isinstance(data, list):
            if not any(
                scalar_matches(defs, item, data, loc) for item in schema_alternatives
            ):
                ret.append(scalar_union_message(defs, schema, data, loc, subject))

        elif isinstance(data, list):
            found = None
            for item in schema_alternatives:
                if is_array(item):
                    found = item
            if found is not None:
                ret += analyze_errors(
                    defs, found, data, loc, subject=subject, guessed=guessed
                )
            else:
                ret.append(no_array_member_message(defs, schema, data, loc, subject))

        elif isinstance(data, dict):
            union = discriminated_union(defs, schema) or deferred_union(defs, schema)
            if union is not None:
                return ret + analyze_discriminated(
                    defs, union, data, loc, guessed=guessed
                )

            tagged = const_tagged_branch(defs, schema, data)
            if tagged is not None:
                tag_key, branch, accepted = tagged
                if branch is None:
                    return ret + [
                        _unknown_const_tag_message(tag_key, accepted, data, loc)
                    ]
                # The tag selected the branch, so it adds no guess of its own;
                # one made above it still stands.
                return ret + analyze_errors(
                    defs, branch, data, loc, subject=subject, guessed=guessed
                )

            bare = _bare_contribute_targets(defs, schema, data, loc)
            if bare:
                return ret + [
                    located_message(loc, bare_contribute_target_diagnostic(bare).text)
                ]

            match_ref = {}
            highest_match = 0
            for item in object_alternatives(defs, schema):
                field_matches = match(item, data)
                if field_matches > highest_match:
                    highest_match = field_matches
                    match_ref = item

            open_mapping = _open_mapping_member(defs, schema)
            if match_ref == {} and open_mapping is not None:
                # No member names these keys, and one takes keys of the user's
                # choosing: `contribute: [{context: {value: x}}]`. Its values
                # are what can be wrong, and if none is, nothing here is.
                ret += analyze_errors(
                    defs, open_mapping, data, loc, subject=subject, guessed=guessed
                )

            elif match_ref == {}:
                ret.append(wrong_type_message(defs, schema, data, loc, subject))

            else:
                # `guessed=True`, and it is not an accident of this call: nothing
                # in the data *selected* `match_ref`, a field count did, and the
                # count is frequently a tie. See `_correction_pool`.
                ret += analyze_errors(
                    defs, match_ref, data, loc, subject=subject, guessed=True
                )
    return ret
