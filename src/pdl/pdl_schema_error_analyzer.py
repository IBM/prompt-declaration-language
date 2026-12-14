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
    no_block_kind_diagnostic,
    prefer,
    scalar_value_diagnostic,
    unknown_tag_diagnostic,
)
from .pdl_location_utils import append, get_source, located_message, source_text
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
    return False


def is_array(schema):
    if "type" in schema:
        return schema["type"] == "array"
    return False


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
    prefer(
        [field for field, _ in _BLOCK_KIND_OF_FIELD if field != "program"],
        # Most-written first, because this list is read by someone who has just
        # been told their mapping names no block. `program` is excluded above:
        # it selects `ErrorBlock`, which the interpreter builds around a failed
        # block and nobody writes by hand.
        (
            "model",
            "code",
            "text",
            "data",
            "call",
            "if",
            "repeat",
            "read",
            "get",
            "function",
            "include",
            "import",
            "array",
            "object",
            "lastOf",
            "sequence",
            "match",
            "map",
            "content",
            "args",
            "factor",
            "aggregator",
            "platform",
            "processor",
        ),
    )
)
"""The fields that name a kind of block, in the order a diagnostic lists them."""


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
            return [_no_block_message(defs, data, unrecognised, loc)] + analyze_errors(
                defs, defs["EmptyBlock"], kept, loc, guessed=guessed
            )
        return analyze_errors(defs, defs["EmptyBlock"], data, loc, guessed=guessed)

    ref_string = union.table.get(tag) if isinstance(tag, str) else None
    if ref_string is None:
        return [_unknown_tag_message(union, data, loc)]
    return analyze_errors(defs, defs[ref_string], data, loc, guessed=guessed)


def _no_block_message(defs, data, unrecognised, loc: PdlLocationType) -> str:
    """E-SCHEMA-007, located at the first offending key and pathed at the block.

    The two differ: the header has to agree with the caret, so it takes the
    key's line, while the `  in <path>` line names the block the claim is about.
    For `- foo: bar` they coincide; for a whole document they do not.
    """
    source = get_source(loc.file)
    keys: list[tuple[str, int | None, int | None]] = []
    for key in unrecognised:
        # The registry is asked directly rather than through `append`, which
        # carries the parent's position down on a miss. Here that would put a
        # caret on the block and label it with the name of a key.
        mark = None if source is None else source.mark(loc.path + [key])
        keys.append((key, None, None) if mark is None else (key, mark.line, mark.col))
    diag = no_block_kind_diagnostic(
        value=data,
        unrecognised=keys,
        kind_fields=BLOCK_KIND_FIELDS,
        near_miss_pool=near_miss_pool(defs),
        in_list=bool(loc.path) and loc.path[-1].startswith("["),
        source=source_text(loc.file),
        known_fields=block_fields_by_kind(defs),
    )
    first = next(
        ((line, col) for _, line, col in keys if line is not None and col is not None),
        None,
    )
    header_loc = (
        loc
        if first is None
        else PdlLocationType(file=loc.file, path=loc.path, line=first[0], col=first[1])
    )
    return located_message(header_loc, diag.text)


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
        line=key_loc.line,
        col=key_loc.col,
        source=source_text(loc.file),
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
        line=key_loc.line,
        col=key_loc.col,
        source=source_text(loc.file),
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


def analyze_errors(  # noqa: C901  # pylint: disable=too-many-return-statements
    defs,
    schema,
    data,
    loc: PdlLocationType,
    *,
    guessed: bool = False,
) -> list[str]:
    """Every way `data` fails `schema`, one independently-located message each.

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
        if "type" in schema:
            the_type = json_types_convert[schema["type"]]
            if (
                the_type is None
                and data is not None
                or not isinstance(data, the_type)  # type: ignore
            ):
                ret.append(
                    located_message(
                        loc,
                        str(data) + " should be of type " + str(the_type),
                        has_body=False,
                    )
                )
        if "enum" in schema:
            if data not in schema["enum"]:
                ret.append(
                    located_message(
                        loc,
                        str(data) + " should be one of: " + str(schema["enum"]),
                        has_body=False,
                    )
                )

    elif "$ref" in schema:
        ref_string = schema["$ref"].split("/")[2]
        ref_type = defs[ref_string]
        ret += analyze_errors(defs, ref_type, data, loc, guessed=guessed)

    elif is_array(schema):
        if not isinstance(data, list):
            ret.append(
                located_message(loc, str(data) + " should be a list", has_body=False)
            )
        else:
            for i, item in enumerate(data):
                newloc = append(loc, "[" + str(i) + "]")
                ret += analyze_errors(
                    defs, schema["items"], item, newloc, guessed=guessed
                )

    elif is_object(schema):
        if not isinstance(data, dict):
            ret.append(
                located_message(loc, str(data) + " should be an object", has_body=False)
            )
        else:
            if "required" in schema.keys():
                required_fields = schema["required"]
                for missing in [f for f in required_fields if f not in data]:
                    ret.append(
                        located_message(
                            loc, "Missing required field: " + missing, has_body=False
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
        if len(schema_alternatives) == 2 and nullable(schema):
            ret += analyze_errors(
                defs, get_non_null_type(schema), data, loc, guessed=guessed
            )

        elif not isinstance(data, dict) and not isinstance(data, list):
            the_type = convert_to_json_type(type(data))
            the_type_exists = False
            for item in schema_alternatives:
                if item == {}:
                    the_type_exists = True
                if "type" in item and item["type"] == the_type:
                    the_type_exists = True
                if "enum" in item and data in item["enum"]:
                    the_type_exists = True
                if "$ref" in item:
                    ref_string = item["$ref"].split("/")[2]
                    ref_type = defs[ref_string]
                    errs = analyze_errors(defs, ref_type, data, loc)
                    the_type_exists = len(errs) == 0
                if the_type_exists:
                    break
            if not the_type_exists:
                ret.append(
                    located_message(
                        loc,
                        str(data) + " should be of type " + str(schema),
                        has_body=False,
                    )
                )

        elif isinstance(data, list):
            found = None
            for item in schema_alternatives:
                if is_array(item):
                    found = item
            if found is not None:
                ret += analyze_errors(defs, found, data, loc, guessed=guessed)
            else:
                ret.append(
                    located_message(
                        loc, str(data) + " should not be a list", has_body=False
                    )
                )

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
                return ret + analyze_errors(defs, branch, data, loc, guessed=guessed)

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
                ret += analyze_errors(defs, open_mapping, data, loc, guessed=guessed)

            elif match_ref == {}:
                ret.append(
                    located_message(
                        loc,
                        str(data) + " should be of type: " + str(schema),
                        has_body=False,
                    )
                )

            else:
                # `guessed=True`, and it is not an accident of this call: nothing
                # in the data *selected* `match_ref`, a field count did, and the
                # count is frequently a tie. See `_correction_pool`.
                ret += analyze_errors(defs, match_ref, data, loc, guessed=True)
    return ret
