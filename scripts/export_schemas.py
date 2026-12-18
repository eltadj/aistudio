"""Pydantic IR -> JSON Schema -> TypeScript (ticket M1-01).

    uv run python scripts/export_schemas.py           # write schema + regenerate ir.ts
    uv run python scripts/export_schemas.py --check   # fail if the committed files are stale

Writes packages/ts-types/schemas/ir.schema.json, then runs json-schema-to-typescript
(`pnpm --filter @studio/ts-types gen:ir`) to produce packages/ts-types/src/ir.ts.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic.json_schema import models_json_schema

from studio_core.ir import EXPORTED_MODELS, IR_VERSION

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "packages" / "ts-types" / "schemas" / "ir.schema.json"
TS_PATH = ROOT / "packages" / "ts-types" / "src" / "ir.ts"


def _strip_property_titles(node: Any) -> Any:
    """Pydantic titles every field; json-schema-to-typescript would emit one alias per title."""
    if isinstance(node, dict):
        out = {k: _strip_property_titles(v) for k, v in node.items()}
        if isinstance(out.get("properties"), dict):
            for prop in out["properties"].values():
                if isinstance(prop, dict):
                    prop.pop("title", None)
        return out
    if isinstance(node, list):
        return [_strip_property_titles(v) for v in node]
    return node


def build_schema() -> dict[str, Any]:
    _, top = models_json_schema(
        [(model, "validation") for model in EXPORTED_MODELS],
        ref_template="#/$defs/{model}",
    )
    defs = _strip_property_titles(top.get("$defs", {}))
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://aistudio.local/schemas/ir-v{IR_VERSION}.json",
        "title": "StudioIR",
        "description": f"AI Animation Studio intermediate representation, ir_version {IR_VERSION}",
        "type": "object",
        # One property per exported model so that every type is reachable from the root.
        "properties": {m.__name__: {"$ref": f"#/$defs/{m.__name__}"} for m in EXPORTED_MODELS},
        "additionalProperties": False,
        "$defs": dict(sorted(defs.items())),
    }


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if committed files are stale")
    args = parser.parse_args()

    text = render(build_schema())
    if args.check:
        current_ts = TS_PATH.read_text() if TS_PATH.exists() else ""
        stale = not SCHEMA_PATH.exists() or SCHEMA_PATH.read_text() != text
        if not stale:
            subprocess.run(["pnpm", "--filter", "@studio/ts-types", "gen:ir"], check=True, cwd=ROOT)
            stale = TS_PATH.read_text() != current_ts
        if stale:
            print("IR schema or TypeScript types are stale: run scripts/export_schemas.py")
            return 1
        print("IR schema and TypeScript types are up to date")
        return 0

    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_PATH.write_text(text)
    print(f"wrote {SCHEMA_PATH.relative_to(ROOT)}")
    subprocess.run(["pnpm", "--filter", "@studio/ts-types", "gen:ir"], check=True, cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
