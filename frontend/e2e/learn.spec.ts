import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema.gen.ts";
import { a11yViolations, expect, recordedBody, test } from "./fixtures.ts";

type Evidence = components["schemas"]["SentenceEvidenceDTO"];
/** The Learn lens groups a level's quotes by role in this order, keeping the course's order. */
const ROLE_ORDER = ["definition", "motivation", "mechanism", "limitation", "result", "other"];
const grouped = (evidence: Evidence[]) =>
  ROLE_ORDER.flatMap((role) => evidence.filter((e) => e.role === role).map((e) => e.text));

type Course = components["schemas"]["CourseDTO"];

const SLUGS = [
  "rag",
  "transformers",
  "hyperspectral-image-fusion",
  "text-to-motion-diffusion-model",
];
const course = (slug: string) => recordedBody<Course>(`GET /api/landscapes/${slug}/course`);

async function sidewaysOverflow(page: Page): Promise<number> {
  return await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
}

test.describe("Learn lens", () => {
  for (const slug of SLUGS) {
    test(`${slug}: every lesson at every level renders its recorded quotes, with no sideways scroll`, async ({
      page,
      guard,
    }) => {
      test.setTimeout(120_000);
      const c = course(slug);
      for (const lesson of c.lessons) {
        for (const level of lesson.levels) {
          await page.goto(`/l/${slug}?lesson=${lesson.id}&level=${level.level}`);
          const article = page.getByRole("article", { name: lesson.title });
          await expect(article).toBeVisible();
          await expect(article.locator("[data-kind='research'] blockquote")).toHaveText(
            grouped(level.evidence),
          );
          await expect(article.locator("[data-kind='gap']")).toHaveCount(level.gap ? 1 : 0);
          expect(await sidewaysOverflow(page), `${lesson.id}/${level.level}`).toBeLessThanOrEqual(
            0,
          );
        }
      }
      expect(guard.errors).toEqual([]);
    });
  }

  test("passes accessibility checks in light and dark, with the notice, labels and a gap", async ({
    page,
    guard,
  }) => {
    const c = course("rag");
    const gapped = c.lessons.find((l) => l.levels.some((v) => v.gap));
    const level = gapped?.levels.find((v) => v.gap)?.level ?? "beginner";
    await page.goto(`/l/rag?lesson=${gapped?.id ?? ""}&level=${level}`);
    await expect(page.getByRole("note", { name: "About this course" })).toContainText(c.notice);
    await expect(page.locator("[data-kind='gap']")).toBeVisible();
    await page.getByText("What the labels mean").click();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    expect(guard.errors).toEqual([]);
  });

  test("a quote opens its paper with the quoted sentence highlighted, by keyboard", async ({
    page,
    guard,
  }, info) => {
    const phone = info.project.name === "phone";
    const c = course("rag");
    const lesson = c.lessons.find((l) => l.levels[0]?.evidence.some((e) => !e.on_map));
    const quote = lesson?.levels[0]?.evidence.find((e) => !e.on_map);
    if (lesson === undefined || quote === undefined)
      throw new Error("no off-map quote at beginner");
    await page.goto(`/l/rag?lesson=${lesson.id}`);
    const open = page
      .getByRole("button", { name: `Read it in its abstract: ${quote.title}` })
      .first();
    await open.focus();
    await page.keyboard.press("Enter");
    const inspector = page.getByRole(phone ? "dialog" : "complementary", { name: "Inspector" });
    await expect(inspector.getByRole("heading", { name: quote.title })).toBeVisible();
    await expect(inspector.locator("mark")).toHaveText(quote.text);
    await expect(inspector.locator("mark")).toBeInViewport();
    expect(await a11yViolations(page)).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    expect(await a11yViolations(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(inspector).toBeHidden();
    await expect(open).toBeFocused();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
    expect(guard.errors).toEqual([]);
  });

  test("progress is kept in this browser and the course resumes there", async ({ page, guard }) => {
    const c = course("transformers");
    await page.goto("/l/transformers");
    await expect(page.getByRole("article", { name: c.lessons[0]?.title })).toBeVisible();
    await page.getByRole("button", { name: "Lesson done" }).click();
    await expect(page.getByRole("button", { name: "Lesson done" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.reload();
    await expect(page.getByRole("article", { name: c.lessons[1]?.title })).toBeVisible();
    await expect(
      page.getByText(`1 of ${String(c.lessons.length)} lessons marked done`),
    ).toBeVisible();
    expect(guard.errors).toEqual([]);
  });
});
