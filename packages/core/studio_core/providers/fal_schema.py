"""The published input schema of each fal endpoint, checked before any request leaves (ST-10).

fal silently ignores a field it does not know: a misnamed field (`image_urls` where the
endpoint reads `reference_image_urls`) sends a request without its references, and the
provider fails later with an unrelated message. Every request an adapter builds is therefore
checked against the OpenAPI document fal publishes for its endpoint, versioned in
`schemas/fal/` (README there): unknown fields, missing required fields, types, enums and
bounds are refused before sending.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from studio_core.errors import ConfigError

SCHEMA_DIR = Path(__file__).parent / "schemas" / "fal"


def schema_file(endpoint: str) -> Path:
    return SCHEMA_DIR / f"{endpoint.strip('/').replace('/', '_')}.json"


@cache
def input_schema(endpoint: str) -> tuple[dict[str, Any], Draft202012Validator]:
    """(the input object schema, a validator resolving the document's `$ref`s)."""
    path = schema_file(endpoint)
    if not path.is_file():
        raise ConfigError(f"no published schema for the fal endpoint {endpoint} ({path.name})")
    document = json.loads(path.read_text(encoding="utf-8"))
    operation = document["paths"][f"/{endpoint.strip('/')}"]["post"]
    ref = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    name = ref.rsplit("/", 1)[-1]
    schema = document["components"]["schemas"][name]
    root = {"$ref": ref, "components": document["components"]}
    return schema, Draft202012Validator(root)


def input_problems(endpoint: str, payload: Mapping[str, Any]) -> list[str]:
    """What fal would ignore or refuse in `payload`, one line per problem (empty: valid)."""
    schema, validator = input_schema(endpoint)
    known = set(schema.get("properties", {}))
    problems = [f"unknown field {name!r}" for name in sorted(set(payload) - known)]
    for error in sorted(validator.iter_errors(dict(payload)), key=lambda e: list(e.path)):
        where = ".".join(str(p) for p in error.path) or "input"
        problems.append(f"{where}: {error.message}")
    return problems
