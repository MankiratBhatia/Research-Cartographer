import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema.gen.ts";
import { a11yViolations, expect, recordedBody, test, useRecording } from "./fixtures.ts";

type Topic = components["schemas"]["TopicSummary"];

const PAPER = "2602.18734";

/** A short description of the focused element: its accessible name or text. */
async function focused(page: Page): Promise<string> {
  return await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "body";
    return (
      el.getAttribute("aria-label") ??
      (el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40) ??
      el.tagName
    );
  });
}

async function tabThrough(page: Page, steps: number): Promise<string[]> {
  const seen: string[] = [];
  for (let i = 0; i < steps; i++) {
    await page.keyboard.press("Tab");
    seen.push(await focused(page));
  }
  return seen;
}

test.describe("app shell", () => {
  test("shows the shell and the workspace frame", async ({ page, guard }, info) => {
    const phone = info.project.name === "phone";
    const rag = recordedBody<Topic[]>("GET /api/topics").find((t) => t.slug === "rag");
    await page.goto("/l/rag?year=2024");
    await expect(page.getByRole("heading", { level: 1, name: rag?.topic ?? "" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Builds paused" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Lenses" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "Learn" })).toBeVisible();
    if (phone) {
      await expect(page.getByRole("complementary", { name: "Workspace rail" })).toBeHidden();
      await expect(page.getByRole("button", { name: "Themes and filters" })).toBeVisible();
    } else {
      const rail = page.getByRole("complementary", { name: "Workspace rail" });
      await expect(rail).toBeVisible();
      await expect(rail.getByRole("region", { name: "Themes" }).getByRole("button")).toHaveCount(7);
      await expect(page.getByRole("button", { name: "Themes and filters" })).toBeHidden();
    }
    // Nothing scrolls sideways at this width.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    expect(guard.errors).toEqual([]);
  });

  test("themes and filters open as a sheet on a phone, under the CSP", async ({
    page,
    guard,
  }, info) => {
    test.skip(info.project.name !== "phone", "the rail is a sheet only on narrow screens");
    await page.goto("/l/rag?year=2024");
    const opener = page.getByRole("button", { name: "Themes and filters" });
    await opener.click();
    const sheet = page.getByRole("dialog", { name: "Themes and filters" });
    await expect(sheet).toBeVisible();
    await expect(sheet.getByText("Year 2024")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
    await expect(opener).toBeFocused();
    expect(guard.errors).toEqual([]);
  });

  test("keyboard alone reaches every control, including the Inspector's close", async ({
    page,
    guard,
  }, info) => {
    const phone = info.project.name === "phone";
    await page.goto(`/l/rag?paper=${PAPER}&year=2024`);
    const close = page.getByRole("button", { name: "Close inspector" });
    // Opening from a link puts focus in the Inspector.
    await expect(close).toBeFocused();
    if (phone) {
      // On a phone the Inspector is a modal sheet: the page behind it is inert, so Tab never
      // lands on page content (it stays in the sheet or leaves for the browser's own controls).
      for (let i = 0; i < 4; i++) {
        await page.keyboard.press("Tab");
        const inPage = await page.evaluate(() => {
          const el = document.activeElement;
          return el !== null && el !== document.body && el.closest("dialog") === null;
        });
        expect(inPage).toBe(false);
      }
      await page.keyboard.press("Escape");
      await expect(close).toBeHidden();
    }

    // Start from the top of the page and Tab through it.
    await page.evaluate(() => {
      (document.activeElement as HTMLElement | null)?.blur();
      window.scrollTo(0, 0);
    });
    const seen = new Set(await tabThrough(page, 60));
    const expected = [
      "Skip to content",
      "NOVARA home",
      "Jump to",
      "Builds paused",
      "Light theme",
      "Dark theme",
      "Match system theme",
      "Learn",
      "Tour",
      "Overview",
      "Map",
      "Themes",
      "Timeline",
      "Matrix",
      "Papers",
      "Open problems",
      "Coverage",
      ...(phone
        ? ["Themes and filters"]
        : ["GraphRAG, 12 papers", "Year 2024, clear filter", "Close inspector"]),
    ];
    for (const name of expected) {
      // The "Jump to" button's name also carries its shortcut hint.
      expect(
        [...seen].some((s) => s === name || s.startsWith(`${name}Ctrl`)),
        `Tab reaches "${name}"`,
      ).toBe(true);
    }
    expect(guard.errors).toEqual([]);
  });

  test("Escape closes the Inspector and a lens link carries the selection", async ({
    page,
    guard,
  }, info) => {
    test.skip(info.project.name === "phone", "on a phone the sheet is modal: the page is inert");
    await page.goto(`/l/rag/map?paper=${PAPER}`);
    const inspector = page.getByRole("complementary", { name: "Inspector" });
    await expect(inspector.getByText(`Paper · arXiv:${PAPER}`)).toBeVisible();
    await page.getByRole("link", { name: "Papers" }).click();
    await expect(page).toHaveURL(new RegExp(`/l/rag/papers\\?paper=${PAPER}$`));
    await expect(inspector).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(inspector).toBeHidden();
    await expect(page).toHaveURL(/\/l\/rag\/papers$/);
    expect(guard.errors).toEqual([]);
  });

  test("the Inspector is a pane, an overlay or a bottom sheet by width", async ({
    page,
    guard,
  }, info) => {
    const phone = info.project.name === "phone";
    const inspector = page.getByRole(phone ? "dialog" : "complementary", { name: "Inspector" });
    const box = async () => {
      const b = await inspector.boundingBox();
      if (b === null) throw new Error("Inspector has no box");
      return b;
    };
    const viewport = page.viewportSize();
    if (viewport === null) throw new Error("no viewport");

    if (phone) {
      await page.goto(`/l/rag?theme=2`);
      await expect(inspector).toBeVisible();
      const b = await box();
      expect(b.width).toBeGreaterThanOrEqual(viewport.width - 1);
      expect(b.y + b.height).toBeGreaterThanOrEqual(viewport.height - 1);
      expect(b.y).toBeGreaterThan(viewport.height / 4);
    } else {
      await page.setViewportSize({ width: 1280, height: 720 });
      await page.goto(`/l/rag?theme=2`);
      const lens = page.locator("#lens");
      await expect(inspector).toBeVisible();
      const pane = await box();
      const canvas = await lens.boundingBox();
      // Three panes: the Inspector sits beside the lens, not over it.
      expect(pane.x).toBeGreaterThanOrEqual((canvas?.x ?? 0) + (canvas?.width ?? 0) - 1);

      await page.setViewportSize({ width: 900, height: 720 });
      const overlay = await box();
      expect(overlay.x + overlay.width).toBeGreaterThanOrEqual(899);
      expect(overlay.x).toBeGreaterThan(450);
      const lens900 = await lens.boundingBox();
      expect((lens900?.x ?? 0) + (lens900?.width ?? 0)).toBeGreaterThan(overlay.x);
    }
    expect(guard.errors).toEqual([]);
  });

  test("an unknown lens and an unknown landscape are fixed not-found pages", async ({
    page,
    guard,
  }) => {
    await page.goto("/l/rag/nonsense");
    await expect(page.getByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
    await page.goto("/l/not-a-stored-topic");
    await expect(
      page.getByRole("heading", { name: "No stored landscape matches this address" }),
    ).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
});

test.describe("command palette (native dialog under the CSP)", () => {
  test("an injected <style> element is blocked, which is why the dialogs are native", async ({
    page,
    guard,
  }) => {
    // Radix's scroll lock (react-remove-scroll) injects exactly this; the policy must not allow it.
    await page.goto("/");
    await expect(page.getByRole("link", { name: "Builds paused" })).toBeVisible();
    const painted = await page.evaluate(() => {
      const style = document.createElement("style");
      style.textContent = "body { outline: 9px solid red; }";
      document.head.append(style);
      return getComputedStyle(document.body).outlineStyle;
    });
    expect(painted).toBe("none");
    expect(guard.errors.some((e) => e.includes("style-src"))).toBe(true);
  });

  test("opens with Ctrl+K, jumps by keyboard, closes with Escape and returns focus", async ({
    page,
    guard,
  }) => {
    await page.goto("/l/rag");
    await expect(page.getByRole("heading", { level: 1, name: "rag" })).toBeVisible();
    await page.getByRole("link", { name: "Papers" }).focus();
    await page.keyboard.press("Control+k");
    const dialog = page.getByRole("dialog", { name: "Jump to" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("combobox")).toBeFocused();
    // The page behind a modal dialog is inert: Tab never lands on page content (it stays in the
    // dialog or leaves the document for the browser's own controls).
    for (let i = 0; i < 6; i++) {
      await page.keyboard.press("Tab");
      const inPage = await page.evaluate(() => {
        const el = document.activeElement;
        return el !== null && el !== document.body && el.closest("dialog") === null;
      });
      expect(inPage).toBe(false);
    }
    await dialog.getByRole("combobox").focus();

    await page.keyboard.type("timeline");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/l\/rag\/timeline$/);
    await expect(dialog).toBeHidden();

    await page.keyboard.press("Control+k");
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    // Focus goes back to where it was.
    await expect(page.locator("body")).not.toBeFocused();
    expect(guard.errors).toEqual([]);
  });

  test("jumps to another landscape and to the status page", async ({ page, guard }) => {
    await page.goto("/");
    await page.getByRole("button", { name: /Jump to/ }).click();
    const dialog = page.getByRole("dialog", { name: "Jump to" });
    await dialog.getByRole("option", { name: /transformers/ }).click();
    await expect(page).toHaveURL(/\/l\/transformers$/);
    await page.keyboard.press("Control+k");
    await page
      .getByRole("dialog", { name: "Jump to" })
      .getByRole("option", { name: "Status" })
      .click();
    await expect(page).toHaveURL(/\/status$/);
    expect(guard.errors).toEqual([]);
  });
});

test.describe("theme", () => {
  test("the stored preference is applied before the app script runs (no flash)", async ({
    page,
    guard,
  }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("novara-theme", "dark");
    });
    // Block the app bundle: only the bootstrap script and the stylesheet can have acted.
    await page.route("**/assets/*.js", (route) => route.abort("blockedbyclient"));
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    const background = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(background).toBe("rgb(22, 21, 19)"); // --bg, dark (#161513)
    expect(guard.errors.filter((e) => !e.includes("ERR_BLOCKED_BY_CLIENT"))).toEqual([]);
  });

  test("a stored light preference beats a dark OS, and the switch persists", async ({
    page,
    guard,
  }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/status");
    await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
    await page.getByRole("button", { name: "Light theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(
      "rgb(245, 243, 238)", // --bg, light (#f5f3ee)
    );
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await expect(page.getByRole("button", { name: "Light theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.getByRole("button", { name: "Match system theme" }).click();
    await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
    expect(guard.errors).toEqual([]);
  });

  test("works when storage is blocked", async ({ page, guard }) => {
    await page.addInitScript(() => {
      Object.defineProperty(window, "localStorage", {
        get() {
          throw new DOMException("denied", "SecurityError");
        },
      });
    });
    await page.goto("/status");
    await expect(page.getByRole("heading", { level: 1, name: "Status" })).toBeVisible();
    await page.getByRole("button", { name: "Dark theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    expect(guard.errors).toEqual([]);
  });
});

test.describe("status page", () => {
  test("explains the recorded health and passes axe in light and dark", async ({ page, guard }) => {
    await page.goto("/status");
    const health = page.getByRole("region", { name: "Service health" });
    await expect(health.getByText("Builds paused")).toBeVisible();
    await expect(health.getByText(/Not run by this API process/)).toBeVisible();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
});

test.describe("accessibility of the workspace", () => {
  for (const scheme of ["light", "dark"] as const) {
    test(`passes axe in ${scheme} mode, Inspector open`, async ({ page, guard }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto(`/l/rag/themes?paper=${PAPER}&year=2024`);
      await expect(page.getByRole("button", { name: "Close inspector" })).toBeVisible();
      expect(await a11yViolations(page)).toEqual([]);
      expect(guard.errors).toEqual([]);
    });

    test(`passes axe in ${scheme} mode with the palette open`, async ({ page, guard }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto("/l/rag");
      await page.keyboard.press("Control+k");
      await expect(page.getByRole("dialog", { name: "Jump to" })).toBeVisible();
      expect(await a11yViolations(page)).toEqual([]);
      expect(guard.errors).toEqual([]);
    });
  }
});

test.describe("generation states from recorded health variants", () => {
  const cases = [
    ["health-generation-available", "Builds available", false],
    ["health-worker-stopped", "Worker unavailable", true],
    ["health-llm-fixtures", "Builds paused", true],
  ] as const;

  for (const [recording, badge, explains] of cases) {
    test(`${recording}: badge, status page and axe`, async ({ page, guard }) => {
      await useRecording(page, recording);
      await page.goto("/status");
      await expect(page.getByRole("link", { name: badge })).toBeVisible();
      const heading = page.getByRole("heading", { name: "About paused builds" });
      await (explains ? expect(heading).toBeVisible() : expect(heading).toBeHidden());
      expect(await a11yViolations(page)).toEqual([]);
      await page.emulateMedia({ colorScheme: "dark" });
      expect(await a11yViolations(page)).toEqual([]);
      expect(guard.errors).toEqual([]);
    });
  }
});
