"""How the schema of a structured answer is sent (ST-32).

The API compiles a schema into a grammar and refuses (400, not billed) those that are too large
to compile: a whole script, with its ten kinds of canon changes, is one. A schema within the
limits of `config/llm.yaml` constrains the answer (`output_config.format`); a larger one is
written in the instructions, and the answer checked here, as every answer is: what does not
follow it is sent back with its errors.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from studio_core.config import SchemaLimits
from studio_core.providers.llm import LLMCall

OPEN, CLOSE = "<schema>", "</schema>"
_ASKED = """

The schema of your answer
{schema}
Answer with one JSON object that follows this schema exactly: every required field is there, \
no other field, null only where the schema allows it. Nothing before it, nothing after it, no \
code fence. Inside a string, escape double quotes and line breaks."""


@dataclass(frozen=True)
class Shape:
    """What makes a schema costly to compile, counted over all its objects."""

    fields: int
    optional: int
    unions: int

    def within(self, limits: SchemaLimits) -> bool:
        return (
            self.fields <= limits.max_fields
            and self.optional <= limits.max_optional
            and self.unions <= limits.max_unions
        )


def measure(schema: dict[str, Any]) -> Shape:
    fields = optional = unions = 0
    left: list[Any] = [schema]
    while left:
        node = left.pop()
        if isinstance(node, list):
            left += node
        elif isinstance(node, dict):
            properties = node.get("properties")
            if node.get("type") == "object" and isinstance(properties, dict):
                fields += len(properties)
                optional += len(set(properties) - set(node.get("required", ())))
            unions += isinstance(node.get("anyOf"), list) or isinstance(node.get("type"), list)
            left += node.values()
    return Shape(fields, optional, unions)


@lru_cache
def shape_of(schema: type[BaseModel]) -> Shape:
    return measure(schema.model_json_schema())


@lru_cache
def schema_text(schema: type[BaseModel]) -> str:
    """The schema as it is written in the instructions, without the titles pydantic adds."""

    def bare(node: Any) -> Any:
        if isinstance(node, list):
            return [bare(n) for n in node]
        if isinstance(node, dict):  # a field may be called "title": its value is a schema
            return {k: bare(v) for k, v in node.items() if k != "title" or isinstance(v, dict)}
        return node

    said = json.dumps(bare(schema.model_json_schema()), ensure_ascii=False, separators=(",", ":"))
    return f"{OPEN}\n{said}\n{CLOSE}"


def written(call: LLMCall, schema: type[BaseModel]) -> LLMCall:
    """`call` with its schema in the instructions instead of a compiled one."""
    if not call.constrained:
        return call
    system = call.system.rstrip() + _ASKED.format(schema=schema_text(schema))
    return call.model_copy(update={"system": system, "constrained": False})


def fitted(call: LLMCall, schema: type[BaseModel], limits: SchemaLimits) -> LLMCall:
    """`call` as it is sent for an answer of that schema."""
    return call if shape_of(schema).within(limits) else written(call, schema)
