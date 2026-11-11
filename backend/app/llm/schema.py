"""Turn a Pydantic model into the JSON schema sent as the structured-output format.

The provider rejects some JSON Schema keywords (length and range limits among them), so
they are removed and each limit is written into the field's description, where the model
can still read it. The limits themselves stay enforced by Pydantic on the reply. Every
object is closed (`additionalProperties: false`) with every property required, and
`$ref`s are inlined so the schema has a single shape.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel

# Keyword -> how its value reads in a description.
_LIMITS: dict[str, str] = {
    "minLength": "at least {} characters",
    "maxLength": "at most {} characters",
    "minItems": "at least {} items",
    "maxItems": "at most {} items",
    "minimum": "at least {}",
    "maximum": "at most {}",
    "exclusiveMinimum": "greater than {}",
    "exclusiveMaximum": "less than {}",
}
_DROPPED = ("title", "default")
_ORDER = {key: index for index, key in enumerate(_LIMITS)}


def _in_table_order(limit: tuple[str, str]) -> int:
    return _ORDER[limit[0]]


class SchemaError(ValueError):
    """The model cannot be expressed as a provider schema."""


def provider_schema(model: type[BaseModel]) -> dict[str, Any]:
    raw = model.model_json_schema()
    definitions: dict[str, Any] = raw.pop("$defs", {})
    result = _convert(raw, definitions, ())
    if not isinstance(result, dict):
        raise SchemaError("the top-level schema must be an object")
    return result


def _convert(node: Any, definitions: dict[str, Any], seen: tuple[str, ...]) -> Any:
    if isinstance(node, list):
        return [_convert(item, definitions, seen) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        name = str(node["$ref"]).removeprefix("#/$defs/")
        if name in seen:
            raise SchemaError(f"recursive reference to {name!r} cannot be inlined")
        if name not in definitions:
            raise SchemaError(f"unresolved reference {node['$ref']!r}")
        return _convert(copy.deepcopy(definitions[name]), definitions, (*seen, name))

    out: dict[str, Any] = {}
    limits: list[tuple[str, str]] = []
    for key, value in node.items():
        if key in _LIMITS:
            limits.append((key, _LIMITS[key].format(value)))
        elif key in _DROPPED:
            continue
        elif key == "properties":
            out[key] = {name: _convert(sub, definitions, seen) for name, sub in value.items()}
        else:
            out[key] = _convert(value, definitions, seen)

    if limits:
        described = "; ".join(text for _, text in sorted(limits, key=_in_table_order))
        existing = out.get("description")
        out["description"] = f"{existing} ({described})" if existing else described.capitalize()
    if out.get("type") == "object":
        out["additionalProperties"] = False
        out["required"] = list(out.get("properties", {}))
    return out
