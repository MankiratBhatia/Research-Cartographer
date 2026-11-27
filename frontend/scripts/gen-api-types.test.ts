// @vitest-environment node
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { describe, expect, it } from "vitest";
import { isStale, OUTPUT_URL, SCHEMA_URL } from "./gen-api-types.ts";

async function scratch(name: string, content: string): Promise<URL> {
  const dir = await mkdtemp(join(tmpdir(), "novara-api-"));
  const path = join(dir, name);
  await writeFile(path, content);
  return pathToFileURL(path);
}

describe("API type staleness check", () => {
  it("passes for the committed contract and generated file", async () => {
    expect(await isStale()).toBe(false);
  });

  it("fails on purpose when the schema changes", async () => {
    const schema = JSON.parse(await readFile(SCHEMA_URL, "utf8")) as {
      components: { schemas: Record<string, { properties: Record<string, unknown> }> };
    };
    const health = schema.components.schemas.HealthResponse;
    if (health === undefined) throw new Error("HealthResponse missing from the contract");
    health.properties.uptime_seconds = { type: "integer", title: "Uptime" };
    expect(await isStale(await scratch("openapi.json", JSON.stringify(schema)))).toBe(true);
  });

  it("fails when the generated file was edited by hand", async () => {
    const edited = (await readFile(OUTPUT_URL, "utf8")) + "\n// hand edit\n";
    expect(await isStale(SCHEMA_URL, await scratch("schema.gen.ts", edited))).toBe(true);
  });

  it("fails when the generated file is missing", async () => {
    const missing = new URL("does-not-exist.ts", await scratch("x", ""));
    expect(await isStale(SCHEMA_URL, missing)).toBe(true);
  });
});
