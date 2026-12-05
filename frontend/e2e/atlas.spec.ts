import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema.gen.ts";
import {
  a11yViolations,
  bodyOf,
  expect,
  recordedBody,
  test,
  useRecording,
  useSequence,
  type Seen,
} from "./fixtures.ts";

type Topic = components["schemas"]["TopicSummary"];
type Health = components["schemas"]["HealthResponse"];
type Accepted = components["schemas"]["JobAccepted"];
type Problem = components["schemas"]["ProblemDetail"];
type Job = components["schemas"]["JobStatusDTO"];

const HYPER = "hyperspectral image fusion";

/** Counts every request that could start a build: any POST. */
function watchPosts(page: Page): string[] {
  const posts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") posts.push(request.url());
  });
  return posts;
}

/**
 * The scratch server's world around one build: its landscape list is empty until the build has
 * been reported complete, then holds the new landscape (both recorded from that server).
 */
async function topicsUntilBuilt(page: Page, built: () => boolean) {
  const before = bodyOf<Topic[]>("topics-empty");
  const after = bodyOf<Topic[]>("topics-after-build");
  await page.route(
    (url) => url.pathname === "/api/topics",
    (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(built() ? after : before),
      }),
  );
}

async function openSearch(page: Page, world: "stored" | "empty" = "stored") {
  await page.goto("/");
  const box = page.getByRole("searchbox", { name: "Research topic" });
  if (world === "empty")
    await expect(page.getByText("No landscapes are stored yet.")).toBeVisible();
  else
    await expect(
      page
        .getByRole("list", { name: "Stored landscapes" })
        .getByRole("link", { name: "rag", exact: true }),
    ).toBeVisible();
  return box;
}

/** Every request that could build is confirmed first (R5.3); confirm it with the keyboard. */
async function confirmBuild(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Build a new landscape" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Build landscape" }).click();
}

test.describe("Atlas, Development Mode", () => {
  test("lists the stored landscapes and passes accessibility checks in light and dark", async ({
    page,
    guard,
  }) => {
    const topics = recordedBody<Topic[]>("GET /api/topics");
    await openSearch(page);
    const register = page.getByRole("list", { name: "Stored landscapes" });
    for (const t of topics)
      await expect(register.getByRole("link", { name: t.topic, exact: true })).toBeVisible();
    // The featured plate, the open problems and the local "Your work" are on the page too.
    await expect(page.getByRole("region", { name: "rag" })).toBeVisible();
    await expect(
      page
        .getByRole("region", { name: "What the papers say they cannot do" })
        .getByRole("listitem"),
    ).toHaveCount(16);
    await expect(page.getByRole("region", { name: "Your work" })).toBeVisible();
    // Nothing scrolls sideways, at either project's width.
    // (clientWidth, not innerWidth: a phone's layout viewport grows to fit wide content.)
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    ).toBeLessThanOrEqual(0);
    // The paused state comes from health, in the API's own words.
    await expect(
      page.getByText(recordedBody<Health>("GET /api/health").generation.detail ?? "", {
        exact: true,
      }),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("filters while typing and opens a stored landscape with no POST", async ({
    page,
    guard,
  }) => {
    const posts = watchPosts(page);
    const box = await openSearch(page);
    await box.fill("TRANSFORM");
    const register = page.getByRole("list", { name: "Stored landscapes" });
    await expect(register.locator(":scope > li")).toHaveCount(1);
    await register.getByRole("link", { name: "transformers", exact: true }).click();
    await expect(page).toHaveURL(/\/l\/transformers$/);
    await expect(page.getByRole("heading", { level: 1, name: "transformers" })).toBeVisible();
    expect(posts).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("keyboard only: Tab to the box, type an exact name, Enter opens it with no POST", async ({
    page,
    guard,
  }) => {
    const posts = watchPosts(page);
    await openSearch(page);
    await page.keyboard.press("Tab"); // skip link
    for (let i = 0; i < 8; i++) {
      if (await page.getByRole("searchbox").evaluate((el) => el === document.activeElement)) break;
      await page.keyboard.press("Tab");
    }
    await expect(page.getByRole("searchbox", { name: "Research topic" })).toBeFocused();
    await page.keyboard.type("rag");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/l\/rag$/);
    expect(posts).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("a topic that is not stored is confirmed, then shows the server's 503 sentence", async ({
    page,
    guard,
  }) => {
    const seen: Seen = [];
    await useRecording(page, "post-paused", { seen });
    const box = await openSearch(page);
    await box.fill("speculative decoding");
    await page.getByRole("button", { name: "Map this topic" }).click();
    const dialog = page.getByRole("dialog", { name: "Build a new landscape" });
    await expect(dialog).toContainText("the server refuses and nothing is built");
    expect(await a11yViolations(page)).toEqual([]);
    expect(seen).toHaveLength(0);
    await confirmBuild(page);

    const notice = page.getByRole("status", { name: "New builds are paused" });
    await expect(notice).toBeVisible();
    await expect(notice).toContainText(bodyOf<Problem>("post-paused").detail ?? "");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(seen).toHaveLength(1);
    // The stored landscapes are still there to open.
    await expect(
      page
        .getByRole("list", { name: "Stored landscapes" })
        .getByRole("link", { name: "rag", exact: true }),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    // The browser logs the 503 response itself; nothing else may be logged.
    expect(guard.errors.filter((e) => !e.includes("503"))).toEqual([]);
  });

  test("a topic the server already holds opens its workspace, even while paused", async ({
    page,
    guard,
  }) => {
    await useRecording(page, "post-cached-variant");
    const box = await openSearch(page);
    await box.fill(`${HYPER}.`);
    await page.getByRole("button", { name: "Map this topic" }).click();
    await confirmBuild(page);
    await expect(page).toHaveURL(/\/l\/hyperspectral-image-fusion$/);
    await expect(page.getByRole("heading", { level: 1, name: HYPER })).toBeVisible();
    expect(guard.errors).toEqual([]);
  });

  test("429 shows the sentence and keeps the action off", async ({ page, guard }) => {
    await useRecording(page, "post-rate-limited");
    const box = await openSearch(page);
    await box.fill("graph neural networks");
    await page.getByRole("button", { name: "Map this topic" }).click();
    await confirmBuild(page);
    const notice = page.getByRole("status", { name: "Too many requests" });
    await expect(notice).toContainText(bodyOf<Problem>("post-rate-limited").detail ?? "");
    await expect(notice).toContainText("about 59 minutes");
    await expect(page.getByRole("button", { name: "Map this topic" })).toBeDisabled();
    expect(await a11yViolations(page)).toEqual([]);
    // The browser logs the 429 response itself; nothing else may be logged.
    expect(guard.errors.filter((e) => !e.includes("429"))).toEqual([]);
  });

  test("explains an unreachable API, then recovers on retry", async ({ page, guard }) => {
    let down = true;
    await page.route("**/api/topics", async (route) => {
      if (down) await route.abort("connectionrefused");
      else await route.fallback();
    });
    await page.goto("/");
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("could not reach the API");
    down = false;
    await alert.getByRole("button", { name: "Try again" }).click();
    await expect(
      page
        .getByRole("list", { name: "Stored landscapes" })
        .getByRole("link", { name: "rag", exact: true }),
    ).toBeVisible();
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
    await openSearch(page);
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
      return ["15px 'Instrument Sans Variable'", "500 20px 'Newsreader Variable'"].map((f) =>
        document.fonts.check(f),
      );
    });
    expect(fonts).toEqual([true, true]);
  });
});

test.describe("Build flow, Generation Mode (FIXTURE-ONLY recordings)", () => {
  // `guard` first, so its fallback handler is registered before (matched after) these routes.
  test.beforeEach(async ({ page, guard }) => {
    void guard;
    await useRecording(page, "health-generation-running");
    await useRecording(page, "topics-empty");
  });

  test("confirms with the keyboard, follows the build to complete and lands in the workspace", async ({
    page,
    guard,
  }) => {
    test.setTimeout(60_000);
    const created = bodyOf<Accepted>("post-created");
    await useRecording(page, "post-created");
    const polls = await useSequence(page, `/api/jobs/${created.job_id}`, [
      "job-queued",
      "job-running-search",
      "job-running-extract",
      "job-running-graph",
      "job-running-map",
      "job-complete",
    ]);
    // The stored landscapes list the new one only once the build has been reported complete.
    await topicsUntilBuilt(page, () => polls.served() >= 6);

    const box = await openSearch(page, "empty");
    await expect(page.getByRole("link", { name: "Builds available" })).toBeVisible();
    await box.fill(HYPER);
    await box.press("Enter");

    // The dialog traps focus; the safe choice is first, and Escape closes it.
    const dialog = page.getByRole("dialog", { name: "Build a new landscape" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
    expect(await a11yViolations(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await box.press("Enter");
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("button", { name: "Build landscape" })).toBeFocused();
    await page.keyboard.press("Enter");

    await expect(page).toHaveURL(new RegExp(`/build/${created.job_id}$`));
    await expect(page.getByRole("heading", { level: 1, name: HYPER })).toBeVisible();
    await expect(page.getByText("Waiting to start")).toBeVisible();
    await expect(page.getByRole("button", { name: "Cancel build" })).toBeVisible();
    await expect(page.getByText("Read papers").locator("xpath=ancestor::li")).toHaveAttribute(
      "aria-current",
      "step",
      { timeout: 15_000 },
    );
    expect(await a11yViolations(page)).toEqual([]);

    await expect(page).toHaveURL(/\/l\/hyperspectral-image-fusion$/, { timeout: 30_000 });
    await expect(page.getByRole("heading", { level: 1, name: HYPER })).toBeVisible();
    // The token is not in the page or any store.
    const token = created.cancel_token ?? "";
    expect(token).not.toBe("");
    const leaked = await page.evaluate(
      (t) =>
        new XMLSerializer().serializeToString(document.documentElement).includes(t) ||
        JSON.stringify([localStorage, sessionStorage].map((s) => Object.entries(s))).includes(t) ||
        location.href.includes(t),
      token,
    );
    expect(leaked).toBe(false);
    expect(guard.errors).toEqual([]);
  });

  test("the Build page passes accessibility checks in light and dark", async ({ page, guard }) => {
    const created = bodyOf<Accepted>("post-created");
    await useSequence(page, `/api/jobs/${created.job_id}`, ["job-running-extract"]);
    await page.goto(`/build/${created.job_id}`);
    await expect(page.getByRole("heading", { level: 1, name: HYPER })).toBeVisible();
    await expect(page.getByRole("progressbar", { name: "Read papers progress" })).toBeVisible();
    await expect(
      page.getByText("Cancelling is only possible from the tab that started the build."),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    expect(guard.errors).toEqual([]);
  });

  test("a failed build shows the API's own title and sentence", async ({ page, guard }) => {
    test.setTimeout(60_000);
    const created = bodyOf<Accepted>("post-created-failing");
    await useRecording(page, "post-created-failing");
    const polls = await useSequence(page, `/api/jobs/${created.job_id}`, [
      "job-failing-queued",
      "job-failing-running-search",
      "job-failing-failed",
    ]);
    const box = await openSearch(page, "empty");
    await box.fill("origami folding robotics");
    await page.getByRole("button", { name: "Map this topic" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Build landscape" }).click();

    const alert = page.getByRole("alert");
    const error = bodyOf<Job>("job-failing-failed").error;
    expect(error).not.toBeNull();
    await expect(alert).toContainText(error?.title ?? "", { timeout: 30_000 });
    await expect(alert).toContainText(error?.detail ?? "");
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    // Polling stopped on the final state.
    const served = polls.served();
    await page.waitForTimeout(2500);
    expect(polls.served()).toBe(served);
    expect(guard.errors).toEqual([]);
  });

  test("Cancel sends the token held in this tab and shows the cancelled build", async ({
    page,
    guard,
  }) => {
    const created = bodyOf<Accepted>("post-created-second");
    const seen: Seen = [];
    await useRecording(page, "post-created-second");
    await useRecording(page, "cancel-accepted", { seen });
    await useSequence(page, `/api/jobs/${created.job_id}`, ["job-second-queued", "job-cancelled"]);
    const box = await openSearch(page, "empty");
    await box.fill("dense passage retrieval");
    await page.getByRole("button", { name: "Map this topic" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Build landscape" }).click();
    await page.getByRole("button", { name: "Cancel build" }).click();
    await expect(page.getByRole("heading", { name: "This build was cancelled" })).toBeVisible();
    expect(seen).toEqual([{ body: undefined, cancelToken: created.cancel_token }]);
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("after a reload the token is gone and the page says who can cancel", async ({
    page,
    guard,
  }) => {
    const created = bodyOf<Accepted>("post-created-second");
    await useRecording(page, "post-created-second");
    await useSequence(page, `/api/jobs/${created.job_id}`, ["job-second-queued"]);
    const box = await openSearch(page, "empty");
    await box.fill("dense passage retrieval");
    await page.getByRole("button", { name: "Map this topic" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Build landscape" }).click();
    await expect(page.getByRole("button", { name: "Cancel build" })).toBeVisible();
    await page.reload();
    await expect(page.getByText("Waiting to start")).toBeVisible();
    await expect(page.getByRole("button", { name: "Cancel build" })).toHaveCount(0);
    await expect(
      page.getByText("Cancelling is only possible from the tab that started the build."),
    ).toBeVisible();
    expect(guard.errors).toEqual([]);
  });

  test("an invalid or unknown build address shows a fixed page", async ({ page, guard }) => {
    await page.goto("/build/not-a-job-id");
    await expect(
      page.getByRole("heading", { name: "This build address is not valid" }),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
});
