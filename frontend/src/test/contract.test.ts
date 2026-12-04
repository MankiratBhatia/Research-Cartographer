import { describe, expect, it } from "vitest";
import { requestSchema, responseContract, validate } from "./contract";
import { allRecorded, build, recorded } from "./fixtures";

describe("recorded fixtures match the current API contract", () => {
  it.each(allRecorded.map((r) => [r.name, r] as const))("%s", (_name, r) => {
    const documented = responseContract(r.request.method, r.request.path, r.status);
    expect(
      documented,
      `the contract documents ${r.request.method} ${r.request.path} → ${String(r.status)}`,
    ).toBeDefined();
    if (documented?.schema === null) {
      // A documented response without a JSON body (204): the recording must have none.
      expect(r.body, "a response without content has no body").toBeNull();
      expect(r.content_type).toBe("");
    } else {
      expect(validate(documented?.schema ?? {}, r.body)).toEqual([]);
    }
    if (r.request.body !== undefined) {
      const schema = requestSchema(r.request.method, r.request.path);
      expect(schema, `the contract documents a request body for ${r.request.path}`).not.toBeNull();
      expect(validate(schema ?? {}, r.request.body)).toEqual([]);
    }
  });

  it("every build recording says it is fixture-only", () => {
    expect(Object.values(build).length).toBeGreaterThan(0);
    for (const r of Object.values(build)) {
      expect((r as { source?: string }).source, r.name).toMatch(/^FIXTURE-ONLY/);
    }
  });
});

describe("the contract checker itself", () => {
  const health = responseContract("GET", "/api/health", 200)?.schema ?? {};

  it("rejects a renamed field, a wrong enum value and an unknown field", () => {
    const body = structuredClone(recorded.health.body) as Record<string, unknown>;
    const generation = body.generation as Record<string, unknown>;
    generation.headline = generation.title;
    delete generation.available;
    body.db = "fine";
    const problems = validate(health, body);
    expect(problems).toContain("$.generation.available: required");
    expect(problems).toContain('$.db: "fine" not in enum');
  });

  it("rejects a field the schema does not allow", () => {
    const topic = { ...recorded.topics.body[0], extra: 1 };
    const schema = responseContract("GET", "/api/topics", 200)?.schema ?? {};
    expect(validate(schema, [topic])).toContain("$[0].extra: not in schema");
  });

  it("tells methods and statuses apart", () => {
    expect(
      responseContract("DELETE", "/api/jobs/b44676cc-5e45-4c99-80a3-736f0b2aa7f4", 204),
    ).toEqual({ schema: null });
    expect(responseContract("GET", "/api/jobs/b44676cc-5e45-4c99-80a3-736f0b2aa7f4", 204)).toBe(
      undefined,
    );
    expect(responseContract("POST", "/api/landscapes", 202)?.schema).not.toBeNull();
    expect(responseContract("GET", "/api/landscapes", 202)).toBe(undefined);
    expect(requestSchema("POST", "/api/landscapes")).not.toBeNull();
    expect(requestSchema("GET", "/api/topics")).toBeNull();
  });
});
