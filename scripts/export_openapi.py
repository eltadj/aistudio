"""Write the API's OpenAPI document to packages/ts-types/openapi.json (ticket M0-05).

pnpm gen:api     # runs this script, then openapi-typescript -> packages/ts-types/src/api.ts
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packages" / "ts-types" / "openapi.json"


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from services.api.main import create_app

    document = create_app().openapi()
    OUT.write_text(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(document.get('paths', {}))} paths)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
