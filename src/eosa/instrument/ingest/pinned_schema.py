"""Make a fast check from the JSON schema of a goppi exchange whose bytes are pinned.

It has only the keywords that those schemas use, and it refuses each other schema. Every object
must be closed. So a value that passes has only keys that the schema names.

A pattern is matched as in ECMAScript: ASCII classes, and `$` only at the end of the text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any, Final, cast

type Check = Callable[[object], bool]
type Schema = Mapping[str, Any]

_NOTES: Final = frozenset({"$schema", "$id", "title", "description", "readOnly"})
_NO_LIMIT: Final = float("inf")


class SchemaNotSupported(ValueError):
    """The schema has a keyword or a form that this module does not know."""


def compile_schema(schema: Schema) -> Check:
    """Give a function that tells if a decoded JSON value fits the schema."""
    keywords = frozenset(schema) - _NOTES
    for name in ("anyOf", "oneOf"):
        if name in keywords:
            _only(keywords, {name})
            return _alternatives([compile_schema(item) for item in schema[name]], name == "oneOf")
    if "const" in keywords:
        _only(keywords, {"const", "type"})
        return _constant(schema["const"])
    if "enum" in keywords:
        _only(keywords, {"enum", "type"})
        return _member(schema["enum"])
    kind = schema.get("type")
    if type(kind) is list:
        _only(keywords, {"type"})
        return _alternatives([compile_schema({"type": item}) for item in cast(Any, kind)], False)
    make = _BY_TYPE.get(cast(str, kind))
    if make is None:
        raise SchemaNotSupported(kind)
    return make(schema, keywords)


def _only(keywords: frozenset[str], allowed: set[str]) -> None:
    if unknown := keywords - allowed:
        raise SchemaNotSupported(sorted(unknown))


def _alternatives(checks: list[Check], exactly_one: bool) -> Check:
    if exactly_one:
        return lambda value: sum(check(value) for check in checks) == 1
    return lambda value: any(check(value) for check in checks)


def _constant(expected: object) -> Check:
    kind = type(expected)
    if kind not in (str, bool, int):
        raise SchemaNotSupported("const")
    return lambda value: type(value) is kind and value == expected


def _member(expected: list[object]) -> Check:
    if any(type(item) is not str for item in expected):
        raise SchemaNotSupported("enum")
    names = frozenset(expected)
    return lambda value: type(value) is str and value in names


def _null(_schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type"})
    return lambda value: value is None


def _flag(_schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type"})
    return lambda value: type(value) is bool


def _number(schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type", "minimum", "maximum", "exclusiveMinimum"})
    # Canonical text has no number such as `1.0`, so an integer always has the type int.
    kinds = (int,) if schema["type"] == "integer" else (int, float)
    low, high = schema.get("minimum", -_NO_LIMIT), schema.get("maximum", _NO_LIMIT)
    above = schema.get("exclusiveMinimum", -_NO_LIMIT)

    def check(value: object) -> bool:
        if type(value) not in kinds:
            return False
        number = cast(float, value)
        return low <= number <= high and (number > above or above == -_NO_LIMIT)

    return check


def _text(schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type", "minLength", "maxLength", "pattern"})
    low, high = schema.get("minLength", 0), schema.get("maxLength", _NO_LIMIT)
    if "pattern" not in keywords:
        return lambda value: type(value) is str and low <= len(value) <= high
    search = re.compile(cast(str, schema["pattern"]), re.ASCII).search
    return lambda value: (
        type(value) is str
        and low <= len(value) <= high
        and "\n" not in value
        and search(value) is not None
    )


def _list(schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type", "items", "prefixItems", "minItems", "maxItems", "uniqueItems"})
    low, high = schema.get("minItems", 0), schema.get("maxItems", _NO_LIMIT)
    first = [compile_schema(item) for item in schema.get("prefixItems", ())]
    if schema.get("items") is False:
        high = min(high, len(first))
    other = compile_schema(schema["items"]) if schema.get("items") else None
    if other is None and high > len(first):
        raise SchemaNotSupported("a list with items of an unknown form")
    unique = schema.get("uniqueItems") is True
    if unique and schema["items"].get("type") != "string":
        raise SchemaNotSupported("uniqueItems")

    def check(value: object) -> bool:
        if type(value) is not list:
            return False
        items = cast(list[object], value)
        if not low <= len(items) <= high:
            return False
        named = all(test(item) for test, item in zip(first, items, strict=False))
        if not named or not (other is None or all(other(item) for item in items[len(first) :])):
            return False
        # Only after the check of each item is it sure that the items are texts.
        return not unique or len(set(items)) == len(items)

    return check


def _record(schema: Schema, keywords: frozenset[str]) -> Check:
    _only(keywords, {"type", "properties", "required", "additionalProperties"})
    if schema.get("additionalProperties") is not False:
        raise SchemaNotSupported("an open object")
    checks = {name: compile_schema(item) for name, item in schema["properties"].items()}
    required = frozenset(schema.get("required", ()))

    def check(value: object) -> bool:
        if type(value) is not dict:
            return False
        fields = cast(dict[str, object], value)
        if not required <= fields.keys():
            return False
        for name, item in fields.items():
            test = checks.get(name)
            if test is None or not test(item):
                return False
        return True

    return check


_BY_TYPE: Final[dict[str, Callable[[Schema, frozenset[str]], Check]]] = {
    "null": _null,
    "boolean": _flag,
    "integer": _number,
    "number": _number,
    "string": _text,
    "array": _list,
    "object": _record,
}
