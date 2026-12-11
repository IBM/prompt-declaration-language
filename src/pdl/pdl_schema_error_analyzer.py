from .pdl_ast import PdlLocationType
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


def analyze_errors(defs, schema, data, loc: PdlLocationType) -> list[str]:  # noqa: C901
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
        ret += analyze_errors(defs, ref_type, data, loc)

    elif is_array(schema):
        if not isinstance(data, list):
            ret.append(
                located_message(loc, str(data) + " should be a list", has_body=False)
            )
        else:
            for i, item in enumerate(data):
                newloc = append(loc, "[" + str(i) + "]")
                ret += analyze_errors(defs, schema["items"], item, newloc)

    elif is_object(schema):
        if not isinstance(data, dict):
            ret.append(
                located_message(loc, str(data) + " should be an object", has_body=False)
            )
        else:
            if "required" in schema.keys():
                required_fields = schema["required"]
                for missing in list(set(required_fields) - set(data.keys())):
                    ret.append(
                        located_message(
                            loc, "Missing required field: " + missing, has_body=False
                        )
                    )
            if "properties" in schema.keys():
                all_fields = schema["properties"].keys()
                extras = list(set(data.keys()) - set(all_fields))
                if (
                    "additionalProperties" in schema
                    and schema["additionalProperties"] is False
                ):
                    for field in extras:
                        nloc = append(loc, field)
                        ret.append(
                            located_message(
                                nloc, "Field not allowed: " + field, has_body=False
                            )
                        )

                valid_fields = list(set(all_fields) & set(data.keys()))
                for field in valid_fields:
                    newloc = append(loc, field)
                    ret += analyze_errors(
                        defs, schema["properties"][field], data[field], newloc
                    )
            if "additionalProperties" in schema.keys() and not isinstance(
                schema["additionalProperties"], bool
            ):
                for key, value in data.items():
                    nloc = append(loc, key)
                    ret += analyze_errors(
                        defs, schema["additionalProperties"], value, nloc
                    )

    elif is_any_of(schema):
        schema_alternatives = alternatives(schema)
        if len(schema_alternatives) == 2 and nullable(schema):
            ret += analyze_errors(defs, get_non_null_type(schema), data, loc)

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
                ret += analyze_errors(defs, found, data, loc)
            else:
                ret.append(
                    located_message(
                        loc, str(data) + " should not be a list", has_body=False
                    )
                )

        elif isinstance(data, dict):
            match_ref = {}
            highest_match = 0
            for item in object_alternatives(defs, schema):
                field_matches = match(item, data)
                if field_matches > highest_match:
                    highest_match = field_matches
                    match_ref = item

            if match_ref == {}:
                ret.append(
                    located_message(
                        loc,
                        str(data) + " should be of type: " + str(schema),
                        has_body=False,
                    )
                )

            else:
                ret += analyze_errors(defs, match_ref, data, loc)
    return ret
