import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema.gen.ts";
import { a11yViolations, expect, recordedBody, test } from "./fixtures.ts";

type Course = components["schemas"]["CourseDTO"];

/**
 * L1: lesson 7 of the rag course ("retrieval"), the lesson with every new part (idea,
 * explanation, diagram, both models and try-it), at four widths in light and dark.
 */
const rag = recordedBody<Course>("GET /api/landscapes/rag/course");
const lesson = rag.lessons.find((l) => l.id === "retrieval");
if (lesson === undefined) throw new Error("the rag recording has no retrieval lesson");
const tryIt = lesson.try_it;
if (tryIt === null) throw new Error("the retrieval lesson has no try-it");
const first = tryIt.queries[0];
if (first === undefined) throw new Error("no try-it question");

const WIDTHS = [1440, 1024, 768, 390];

async function sidewaysOverflow(page: Page): Promise<number> {
  return await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
}

/**
 * Visible text set below 13 px in the lesson and the lesson path (the L1 floor), as "size: text". The shell and
 * the workspace frame are redesigned in later steps and are not held to it yet.
 */
async function smallText(page: Page): Promise<string[]> {
  return await page.evaluate(() => {
    const small: string[] = [];
    const roots = [
      document.querySelector("article[aria-labelledby='lesson-title']"),
      document.querySelector("nav[aria-label='Lessons']"),
    ];
    if (roots.some((r) => r === null)) return ["no lesson article or lesson path"];
    for (const root of roots as Element[]) {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
        const text = node.textContent?.trim() ?? "";
        const element = node.parentElement;
        if (text === "" || element === null || element.closest("[aria-hidden='true']") !== null)
          continue;
        if (element.getClientRects().length === 0) continue; // not rendered
        const size = parseFloat(getComputedStyle(element).fontSize);
        if (size < 13) small.push(`${String(size)}px: ${text.slice(0, 40)}`);
      }
    }
    return small;
  });
}

test.describe("Lesson page (L1)", () => {
  for (const width of WIDTHS) {
    test(`lesson 7 at ${String(width)} px: every part shown, no sideways scroll, axe in light and dark`, async ({
      page,
      guard,
    }, info) => {
      test.skip(
        info.project.name === "phone",
        "widths are set explicitly; the desktop run covers them",
      );
      test.setTimeout(90_000);
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/l/rag?lesson=retrieval&level=technical");
      const article = page.getByRole("article", { name: lesson.title });
      await expect(article).toBeVisible();
      await expect(article.getByRole("region", { name: "The idea", exact: true })).toContainText(
        lesson.idea ?? "",
      );
      await expect(
        article.getByRole("img", { name: lesson.diagram?.description ?? "" }),
      ).toBeVisible();

      await article.getByRole("button", { name: "Show the model without answering" }).click();
      const slider = article.getByRole("slider", { name: /k =/ });
      await slider.fill("5");
      await expect(article.getByText(/Page A comes before page B/)).toBeVisible();

      const both = article.getByRole("group", { name: `Both: top ${String(tryIt.top)}` });
      await expect(both.getByRole("listitem")).toHaveCount(first.both.length);
      await expect(both).toBeVisible();
      const keyword = article.getByRole("group", { name: `Keyword: top ${String(tryIt.top)}` });
      if (width < 640) {
        await expect(keyword).toBeHidden();
        await article.getByRole("tab", { name: "Keyword" }).click();
        await expect(keyword).toBeVisible();
        await expect(both).toBeHidden();
      } else {
        await expect(keyword).toBeVisible();
      }
      await expect(keyword.getByRole("listitem").first()).toContainText(
        first.keyword[0]?.title ?? "",
      );

      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
      expect(await smallText(page)).toEqual([]);
      expect(await a11yViolations(page)).toEqual([]);
      await page.emulateMedia({ colorScheme: "dark" });
      expect(await a11yViolations(page)).toEqual([]);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
      expect(guard.errors).toEqual([]);
    });
  }

  test("an On this page link scrolls to its section and keeps the lesson", async ({
    page,
    guard,
  }) => {
    await page.goto("/l/rag?lesson=retrieval");
    const nav = page.getByRole("navigation", { name: "On this page" });
    await nav.getByRole("link", { name: "Try it on this course’s papers" }).click();
    await expect(page).toHaveURL(/\/l\/rag\?lesson=retrieval#lesson-try$/);
    await expect(
      page.getByRole("heading", { name: "Try it on this course’s papers" }),
    ).toBeInViewport();
    await expect(page.getByRole("article", { name: lesson.title })).toBeVisible();
    expect(guard.errors).toEqual([]);
  });

  test("the fonts are the L1 pair: Newsreader for reading, Instrument Sans for the interface", async ({
    page,
    guard,
  }) => {
    await page.goto("/l/rag?lesson=retrieval");
    const heading = page.getByRole("heading", { level: 3, name: lesson.title });
    await expect(heading).toBeVisible();
    const fonts = await page.evaluate(async () => {
      await document.fonts.ready;
      return [
        document.fonts.check("500 20px 'Newsreader Variable'"),
        document.fonts.check("15px 'Instrument Sans Variable'"),
      ];
    });
    expect(fonts).toEqual([true, true]);
    expect(await heading.evaluate((h) => getComputedStyle(h).fontFamily)).toContain("Newsreader");
    expect(guard.errors).toEqual([]);
  });
});
