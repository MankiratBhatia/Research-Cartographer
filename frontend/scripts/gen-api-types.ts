/**
 * Generates src/api/schema.gen.ts from the committed API contract, docs/api/openapi.json.
 *
 *   node scripts/gen-api-types.ts           write the file
 *   node scripts/gen-api-types.ts --check   exit 1 if the file is missing or stale (CI)
 *
 * The backend regenerates the contract with `make openapi` (a backend test fails when it is
 * stale); this check closes the loop on the frontend side, so the types are never hand-written
 * and never drift from the API.
 */
import { readFile, writeFile } from "node:fs/promises";
import openapiTS, { astToString, type OpenAPI3 } from "openapi-typescript";

export const SCHEMA_URL = new URL("../../docs/api/openapi.json", import.meta.url);
export const OUTPUT_URL = new URL("../src/api/schema.gen.ts", import.meta.url);

const HEADER = `/**
 * GENERATED from docs/api/openapi.json by \`npm run gen:api\`. Do not edit by hand.
 * \`npm run check:api\` fails when this file and the contract disagree.
 */

`;

export async function generate(schemaUrl: URL = SCHEMA_URL): Promise<string> {
  // The committed contract has only local $refs, so generation is offline.
  const schema = JSON.parse(await readFile(schemaUrl, "utf8")) as OpenAPI3;
  const ast = await openapiTS(schema);
  return HEADER + astToString(ast);
}

async function readOrNull(url: URL): Promise<string | null> {
  try {
    return await readFile(url, "utf8");
  } catch {
    return null;
  }
}

/** True when the generated file is missing or differs from what the schema produces. */
export async function isStale(
  schemaUrl: URL = SCHEMA_URL,
  outputUrl: URL = OUTPUT_URL,
): Promise<boolean> {
  return (await readOrNull(outputUrl)) !== (await generate(schemaUrl));
}

async function main(): Promise<void> {
  if (process.argv.includes("--check")) {
    if (await isStale()) {
      console.error(
        "src/api/schema.gen.ts is stale or missing: run `npm run gen:api` (after `make openapi`).",
      );
      process.exit(1);
    }
    console.log("API types match docs/api/openapi.json.");
    return;
  }
  await writeFile(OUTPUT_URL, await generate());
  console.log("Wrote src/api/schema.gen.ts from docs/api/openapi.json.");
}

if (import.meta.url === `file://${process.argv[1] ?? ""}`) {
  await main();
}
