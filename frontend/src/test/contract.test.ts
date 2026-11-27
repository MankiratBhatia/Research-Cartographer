import { describe, expect, it } from "vitest";
import { responseSchema, validate } from "./contract";
import { recorded } from "./fixtures";

describe("recorded fixtures match the current API contract", () => {
  it.each(Object.values(recorded).map((r) => [r.name, r] as const))("%s", (_name, r) => {
    const schema = responseSchema(r.request.path, r.status);
    expect(schema, `the contract documents ${r.request.path} → ${String(r.status)}`).not.toBeNull();
    expect(validate(schema ?? {}, r.body)).toEqual([]);
  });
});

describe("the contract checker itself", () => {
  const health = responseSchema("/api/health", 200) ?? {};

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
    const schema = responseSchema("/api/topics", 200) ?? {};
    expect(validate(schema, [topic])).toContain("$[0].extra: not in schema");
  });
});
