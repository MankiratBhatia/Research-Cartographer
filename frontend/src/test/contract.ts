/**
 * A small validator for the JSON Schema subset FastAPI emits in docs/api/openapi.json, so the
 * recorded fixtures can be checked against the current contract. Test code only.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

type Schema = Record<string, unknown>;

interface OpenApi {
  paths: Record<
    string,
    Record<string, { responses: Record<string, Schema>; requestBody?: Schema }>
  >;
  components: { schemas: Record<string, Schema> };
}

const here = dirname(fileURLToPath(import.meta.url));
export const contract = JSON.parse(
  readFileSync(resolve(here, "../../../docs/api/openapi.json"), "utf8"),
) as OpenApi;

function deref(schema: Schema): Schema {
  const ref = schema.$ref;
  if (typeof ref !== "string") return schema;
  const name = ref.replace("#/components/schemas/", "");
  const target = contract.components.schemas[name];
  if (target === undefined) throw new Error(`unknown $ref ${ref}`);
  return target;
}

function typeOf(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
  return typeof value;
}

const KNOWN = new Set([
  "$ref",
  "type",
  "enum",
  "const",
  "anyOf",
  "oneOf",
  "allOf",
  "properties",
  "required",
  "additionalProperties",
  "items",
  "title",
  "description",
  "default",
  "format",
  "examples",
  "minimum",
  "maximum",
  "minLength",
  "maxLength",
  "pattern",
  "exclusiveMinimum",
  "minItems",
  "maxItems",
  "discriminator",
]);

/** Problems found in `value` against `schema`, as "path: message" strings. */
export function validate(schema: Schema, value: unknown, path = "$"): string[] {
  const s = deref(schema);
  for (const key of Object.keys(s)) {
    if (!KNOWN.has(key)) return [`${path}: schema keyword ${key} is not supported by the checker`];
  }
  if (Array.isArray(s.allOf)) return (s.allOf as Schema[]).flatMap((x) => validate(x, value, path));
  for (const key of ["anyOf", "oneOf"] as const) {
    const options = s[key];
    if (Array.isArray(options)) {
      const ok = (options as Schema[]).some((x) => validate(x, value, path).length === 0);
      return ok ? [] : [`${path}: matches none of ${key}`];
    }
  }
  if ("const" in s && value !== s.const) return [`${path}: expected ${JSON.stringify(s.const)}`];
  if (Array.isArray(s.enum) && !s.enum.includes(value)) {
    return [`${path}: ${JSON.stringify(value)} not in enum`];
  }
  const actual = typeOf(value);
  if (typeof s.type === "string") {
    const fits = s.type === actual || (s.type === "number" && actual === "integer");
    if (!fits) return [`${path}: expected ${s.type}, got ${actual}`];
  }
  const problems: string[] = [];
  if (actual === "object" && (s.type === "object" || s.properties !== undefined)) {
    const obj = value as Record<string, unknown>;
    const props = (s.properties ?? {}) as Record<string, Schema>;
    for (const name of (s.required ?? []) as string[]) {
      if (!(name in obj)) problems.push(`${path}.${name}: required`);
    }
    for (const [name, v] of Object.entries(obj)) {
      const sub = props[name];
      if (sub !== undefined) problems.push(...validate(sub, v, `${path}.${name}`));
      else if (s.additionalProperties === false) problems.push(`${path}.${name}: not in schema`);
      else if (typeof s.additionalProperties === "object" && s.additionalProperties !== null) {
        problems.push(...validate(s.additionalProperties as Schema, v, `${path}.${name}`));
      }
    }
  }
  if (actual === "array" && s.items !== undefined) {
    (value as unknown[]).forEach((v, i) =>
      problems.push(...validate(s.items as Schema, v, `${path}[${String(i)}]`)),
    );
  }
  return problems;
}

function operation(method: string, path: string) {
  const pathname = path.split("?")[0] ?? path;
  for (const [template, ops] of Object.entries(contract.paths)) {
    const pattern = new RegExp(
      "^" +
        template.replace(/\{[^}]+:path\}|\{[^}]+\}/g, (m) =>
          m.includes(":path") ? ".+" : "[^/]+",
        ) +
        "$",
    );
    if (pattern.test(pathname)) return ops[method.toLowerCase()];
  }
  return undefined;
}

/**
 * What the contract documents for a recorded call, by method, path and status: `undefined` when
 * it documents no such response, `{ schema: null }` when it documents a response without a JSON
 * body (a 204), otherwise the body's schema.
 */
export function responseContract(
  method: string,
  path: string,
  status: number,
): { schema: Schema | null } | undefined {
  const response = operation(method, path)?.responses[String(status)];
  if (response === undefined) return undefined;
  const content = response.content as Record<string, { schema?: Schema }> | undefined;
  return { schema: content?.["application/json"]?.schema ?? null };
}

/** The documented JSON request body schema for a method and path, or null when there is none. */
export function requestSchema(method: string, path: string): Schema | null {
  const body = operation(method, path)?.requestBody as
    { content?: Record<string, { schema?: Schema }> } | undefined;
  return body?.content?.["application/json"]?.schema ?? null;
}
