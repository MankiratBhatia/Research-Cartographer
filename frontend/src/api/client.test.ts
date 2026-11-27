import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { recorded } from "../test/fixtures";
import { replay, server, takeUnhandled } from "../test/server";
import { api, unwrap } from "./client";
import { ApiError } from "./errors";

async function caught(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
  throw new Error("expected the call to fail");
}

describe("typed client", () => {
  it("returns typed data for a recorded success", async () => {
    const health = await unwrap(() => api.GET("/api/health"));
    expect(health.generation.available).toBe(false);
    expect(health.generation.reason).toBe("NEW_JOBS_DISABLED");
  });

  it("turns a recorded problem into an ApiError", async () => {
    server.use(http.get("*/api/landscapes/:slug", () => replay(recorded.landscapeNotFound)));
    const error = await caught(
      unwrap(() =>
        api.GET("/api/landscapes/{slug}", { params: { path: { slug: "no-such-topic" } } }),
      ),
    );
    expect(error.kind).toBe("problem");
    expect(error.code).toBe("LANDSCAPE_NOT_FOUND");
  });

  it("reports a refused connection as a network error", async () => {
    server.use(http.get("*/api/health", () => HttpResponse.error()));
    const error = await caught(unwrap(() => api.GET("/api/health")));
    expect(error.kind).toBe("network");
    expect(error.status).toBeNull();
  });

  it("reports an unreadable success body as malformed", async () => {
    server.use(
      http.get(
        "*/api/topics",
        () =>
          new HttpResponse("<html>proxy</html>", {
            status: 200,
            headers: { "Content-Type": "text/html" },
          }),
      ),
    );
    const error = await caught(unwrap(() => api.GET("/api/topics")));
    expect(error.kind).toBe("malformed");
  });

  it("never reaches a real network: a request without a handler is rejected and recorded", async () => {
    const error = await caught(
      unwrap(() =>
        api.GET("/api/papers/{arxiv_id}", { params: { path: { arxiv_id: "2401.00001" } } }),
      ),
    );
    expect(error.kind).toBe("network");
    // setup.ts fails any test that leaves this list non-empty; this one empties it on purpose.
    expect(takeUnhandled()).toEqual(["GET http://localhost:3000/api/papers/2401.00001"]);
  });

  it("rethrows an abort untouched", async () => {
    const controller = new AbortController();
    controller.abort();
    await expect(
      unwrap(() => api.GET("/api/health", { signal: controller.signal })),
    ).rejects.toMatchObject({ name: "AbortError" });
  });

  it("sends no credentials and asks for JSON or problem JSON", async () => {
    const spy = vi.spyOn(globalThis, "fetch");
    await unwrap(() => api.GET("/api/health"));
    const request = spy.mock.calls[0]?.[0];
    expect(request).toBeInstanceOf(Request);
    expect((request as Request).credentials).toBe("omit");
    expect((request as Request).headers.get("Accept")).toBe(
      "application/json, application/problem+json",
    );
  });
});
