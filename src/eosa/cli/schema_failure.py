"""Describe a JSON Schema refusal with contract-side facts only.

The description names where the refused member sits and what the installed contract
expects there. It never copies an input value, an input-chosen member name, or the
validator's message text: path segments come from the contract's declared property
names and from array indices, and expected values come from the contract.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import cast

from jsonschema.exceptions import ValidationError

# Keywords whose refusal is reported. A refusal under any other keyword carries no
# description.
KEYWORDS = (
    "additionalProperties",
    "anyOf",
    "const",
    "contains",
    "dependentRequired",
    "enum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "format",
    "maxContains",
    "maxItems",
    "maxLength",
    "maxProperties",
    "maximum",
    "minContains",
    "minItems",
    "minLength",
    "minProperties",
    "minimum",
    "multipleOf",
    "not",
    "oneOf",
    "pattern",
    "required",
    "type",
    "uniqueItems",
)
# Keywords whose own value is a contract constraint that can be reported as expected.
_VALUE_KEYWORDS = frozenset(
    {
        "const",
        "enum",
        "exclusiveMaximum",
        "exclusiveMinimum",
        "format",
        "maxContains",
        "maxItems",
        "maxLength",
        "maxProperties",
        "maximum",
        "minContains",
        "minItems",
        "minLength",
        "minProperties",
        "minimum",
        "multipleOf",
        "pattern",
        "type",
        "uniqueItems",
    }
)
# The same constraints, plus ``required``, summarize one ``oneOf``/``anyOf`` branch.
_BRANCH_KEYWORDS = _VALUE_KEYWORDS | {"required"}
MAX_PATH_LENGTH = 512
MAX_TEXT_LENGTH = 256
MAX_LIST_ITEMS = 64
MAX_BRANCHES = 8
MAX_EXPECTED_BYTES = 4096
_SEGMENT = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_.-]*|0|[1-9][0-9]*)\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

type Scalar = str | int | bool | None
type Value = Scalar | list[Scalar]


def _scalar(value: object) -> bool:
    if value is None or type(value) is bool:
        return True
    if type(value) is int:
        return True
    return type(value) is str and len(value) <= MAX_TEXT_LENGTH and _CONTROL.search(value) is None


def _value(value: object) -> Value | None:
    """A scalar, or a bounded list of scalars; anything else is not reported."""
    if _scalar(value):
        return cast(Scalar, value)
    if type(value) is list:
        items = cast(list[object], value)
        if len(items) <= MAX_LIST_ITEMS and all(_scalar(item) for item in items):
            return cast(list[Scalar], list(items))
    return None


def _branch(schema: object) -> dict[str, Value] | None:
    """The reportable scalar constraints of one alternative, or None if it has none."""
    if not isinstance(schema, Mapping):
        return None
    schema = cast(Mapping[str, object], schema)
    summary: dict[str, Value] = {}
    for keyword in sorted(_BRANCH_KEYWORDS & schema.keys()):
        value = _value(schema[keyword])
        if value is None:
            return None
        summary[keyword] = value
    return summary or None


def _missing_required(error: ValidationError) -> Value | None:
    """Contract names absent from the refused object; membership is all that is read."""
    instance: object = error.instance
    value: object = error.validator_value
    present: Mapping[str, object] = (
        cast(Mapping[str, object], instance) if isinstance(instance, Mapping) else {}
    )
    names = cast(list[object], value) if type(value) is list else []
    return _value([name for name in names if name not in present])


def _allowed_names(error: ValidationError) -> Value | None:
    """The declared property names of a closed object; none if input-named members are allowed."""
    node: object = error.schema
    schema: Mapping[str, object] = (
        cast(Mapping[str, object], node) if isinstance(node, Mapping) else {}
    )
    properties = schema.get("properties", {})
    if error.validator_value is not False or "patternProperties" in schema:
        return None
    if not isinstance(properties, Mapping):
        return None
    return _value(sorted(cast(Mapping[str, object], properties)))


def _alternatives(error: ValidationError) -> list[dict[str, Value]] | None:
    """Each oneOf/anyOf branch's scalar constraints, or none if any branch has none."""
    branches = error.validator_value
    if type(branches) is not list or len(cast(list[object], branches)) > MAX_BRANCHES:
        return None
    summaries = [_branch(branch) for branch in cast(list[object], branches)]
    if any(summary is None for summary in summaries):
        return None
    return cast(list[dict[str, Value]], summaries)


_EXPECTED: dict[str, Callable[[ValidationError], object]] = {
    "required": _missing_required,
    "additionalProperties": _allowed_names,
    "oneOf": _alternatives,
    "anyOf": _alternatives,
}


def _expected(error: ValidationError) -> object:
    keyword = cast(str, error.validator)
    if keyword in _VALUE_KEYWORDS:
        return _value(error.validator_value)
    describe_keyword = _EXPECTED.get(keyword)
    return describe_keyword(error) if describe_keyword is not None else None


# Keywords whose subschema applies to the same instance; their argument (a branch index
# or a dependency name) is a contract token, so the walk skips it.
_INDEXED_APPLICATORS = frozenset({"allOf", "anyOf", "oneOf", "dependentSchemas"})
_SAME_INSTANCE = frozenset({"not", "if", "then", "else", "$ref", "$dynamicRef"})
_ARRAY_MEMBERS = frozenset({"items", "contains", "unevaluatedItems"})


def _step(
    schema_path: Sequence[object], index: int, member: object
) -> tuple[int, str | None] | None:
    """Advance one schema-path keyword: (next index, consumed pointer segment) or stop.

    Anything else is the refused keyword itself, or one whose members the input names.
    """
    token = schema_path[index]
    name = schema_path[index + 1] if index + 1 < len(schema_path) else None
    step: tuple[int, str | None] | None = None
    if token == "properties":
        if type(name) is str and member == name and _SEGMENT.fullmatch(name) is not None:
            step = index + 2, name
    elif token in _ARRAY_MEMBERS or token == "prefixItems":
        if type(member) is int and member >= 0:
            step = index + (2 if token == "prefixItems" else 1), str(member)
    elif token in _INDEXED_APPLICATORS:
        step = index + 2, None
    elif token in _SAME_INSTANCE:
        step = index + 1, None
    return step


def _contract_path(error: ValidationError) -> str:
    """The refused member's pointer, cut before the first segment the contract does not name.

    The walk follows the schema path, which holds only contract tokens: a property
    name after ``properties`` and an array position after ``items``-like keywords.
    Members reached through ``additionalProperties``, ``patternProperties`` or
    ``propertyNames`` were named by the input, so the pointer stops at their parent.
    """
    schema_path = list(error.absolute_schema_path)
    instance_path = list(error.absolute_path)
    segments: list[str] = []
    index = 0
    while index < len(schema_path):
        member = instance_path[len(segments)] if len(segments) < len(instance_path) else None
        step = _step(schema_path, index, member)
        if step is None:
            break
        index, segment = step
        if segment is not None:
            segments.append(segment)
    pointer = "".join(f"/{segment}" for segment in segments)
    while len(pointer) > MAX_PATH_LENGTH:
        pointer = pointer.rsplit("/", 1)[0]
    return pointer


def describe(error: ValidationError) -> dict[str, object] | None:
    """Contract-side facts about one schema refusal, or None when none can be reported."""
    keyword = error.validator
    if type(keyword) is not str or keyword not in KEYWORDS:
        return None
    failure: dict[str, object] = {"path": _contract_path(error), "keyword": keyword}
    expected = _expected(error)
    if (expected is not None or keyword == "const" and error.validator_value is None) and len(
        json.dumps(expected, ensure_ascii=True, separators=(",", ":"))
    ) <= MAX_EXPECTED_BYTES:
        failure["expected"] = expected
    return failure
