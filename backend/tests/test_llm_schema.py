from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.extraction.schemas import ExtractionOutput
from app.llm.schema import SchemaError, provider_schema

FIXTURES = Path(__file__).parent / "fixtures" / "llm"
UNSUPPORTED = {
    "maxItems",
    "minItems",
    "maxLength",
    "minLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
}


def walk(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(walk(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(walk(item))
    return found


SCHEMA = provider_schema(ExtractionOutput)


def test_unsupported_keywords_and_refs_are_gone():
    for node in walk(SCHEMA):
        assert not UNSUPPORTED & set(node), node
        assert "$ref" not in node and "$defs" not in node


def test_every_object_is_closed_and_requires_every_property():
    objects = [n for n in walk(SCHEMA) if n.get("type") == "object"]
    assert len(objects) > 2
    for node in objects:
        assert node["additionalProperties"] is False
        assert node["required"] == list(node["properties"])


def test_limits_move_into_descriptions():
    props = SCHEMA["properties"]
    assert props["contributions"]["description"] == "At most 4 items"
    assert props["confidence"]["description"] == "At least 0.0; at most 1.0"
    claim = props["contributions"]["items"]
    assert "at most 120 characters" in claim["properties"]["text"]["description"]
    assert claim["properties"]["evidence"]["description"] == "At most 3 items"


def test_the_paper_type_enum_survives():
    assert SCHEMA["properties"]["paper_type"]["enum"][0] == "method"


def test_a_recorded_good_output_has_exactly_the_schemas_shape():
    good = json.loads((FIXTURES / "good.json").read_text())
    assert set(good) == set(SCHEMA["required"])
    ExtractionOutput.model_validate(good)


def test_an_existing_description_keeps_its_text():
    from pydantic import Field

    class Model(BaseModel):
        name: str = Field(description="The name", max_length=5)

    schema = provider_schema(Model)
    assert schema["properties"]["name"]["description"] == "The name (at most 5 characters)"
    assert "default" not in schema["properties"]["name"]


def test_a_recursive_model_is_refused():
    class Node(BaseModel):
        children: list[Node]

    with pytest.raises(SchemaError, match="recursive"):
        provider_schema(Node)
