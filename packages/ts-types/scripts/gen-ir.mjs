// JSON Schema (exported from Pydantic) -> TypeScript. Run through scripts/export_schemas.py.
import { readFile, writeFile } from "node:fs/promises";
import { compile } from "json-schema-to-typescript";

const here = new URL("..", import.meta.url);
const schema = JSON.parse(await readFile(new URL("schemas/ir.schema.json", here), "utf8"));

const ts = await compile(schema, "StudioIR", {
  bannerComment:
    "/* eslint-disable */\n/**\n * Generated from packages/ts-types/schemas/ir.schema.json by scripts/export_schemas.py.\n * Do not edit by hand: change studio_core/ir and regenerate.\n */",
  unreachableDefinitions: true,
  additionalProperties: false,
  strictIndexSignatures: true,
  format: true,
  style: { singleQuote: false, semi: true, trailingComma: "all", printWidth: 100 },
});

await writeFile(new URL("src/ir.ts", here), ts);
console.log("wrote packages/ts-types/src/ir.ts");
