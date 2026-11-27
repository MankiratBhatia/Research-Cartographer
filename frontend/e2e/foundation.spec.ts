import type { components } from "../src/api/schema.gen.ts";
import { a11yViolations, expect, recordedBody, test } from "./fixtures.ts";

type Health = components["schemas"]["HealthResponse"];
type Topic = components["schemas"]["TopicSummary"];

test.describe("foundation build", () => {
  test("shows recorded Development Mode health and the stored landscapes", async ({
    page,
    guard,
  }) => {
    const health = recordedBody<Health>("GET /api/health");
    const topics = recordedBody<Topic[]>("GET /api/topics");

    await page.goto("/");
    const api = page.getByRole("region", { name: "API" });
    await expect(api.getByText(health.generation.title ?? "")).toBeVisible();
    await expect(api.getByText(health.generation.detail ?? "")).toBeVisible();
    const stored = page.getByRole("region", { name: "Stored landscapes" });
    for (const t of topics) await expect(stored.getByText(t.topic)).toBeVisible();

    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("passes accessibility checks in dark mode", async ({ page, guard }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/");
    await expect(
      page.getByRole("region", { name: "Stored landscapes" }).getByRole("list"),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("explains an unreachable API, then recovers on retry", async ({ page, guard }) => {
    let down = true;
    await page.route("**/api/health", async (route) => {
      if (down) await route.abort("connectionrefused");
      else await route.fallback();
    });
    await page.goto("/");
    const alert = page.getByRole("region", { name: "API" }).getByRole("alert");
    await expect(alert).toContainText("could not reach the API");

    down = false;
    await alert.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("region", { name: "API" }).getByText("Reachable")).toBeVisible();
    // The refused requests are logged by the browser; nothing else may be.
    expect(guard.errors.filter((e) => !e.includes("net::ERR_CONNECTION_REFUSED"))).toEqual([]);
  });

  test("renders a not-found page for unknown addresses", async ({ page, guard }) => {
    await page.goto("/no/such/page");
    await expect(page.getByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("enforces the content security policy and serves its own fonts", async ({ page, guard }) => {
    await page.goto("/");
    await expect(page.getByRole("region", { name: "API" }).getByText("Reachable")).toBeVisible();

    const injected = await page.evaluate(() => {
      const s = document.createElement("script");
      s.textContent = "window.__novaraInjected = true";
      document.head.append(s);
      return (window as unknown as { __novaraInjected?: boolean }).__novaraInjected ?? false;
    });
    expect(injected).toBe(false);
    expect(guard.errors.some((e) => e.includes("Content Security Policy"))).toBe(true);

    const fonts = await page.evaluate(async () => {
      await document.fonts.ready;
      return ["15px 'IBM Plex Sans'", "600 20px 'Space Grotesk'"].map((f) =>
        document.fonts.check(f),
      );
    });
    expect(fonts).toEqual([true, true]);
  });
});
