import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Course } from "../../api/types";
import { groupByRole } from "../../data/courseModel";
import { CONTENT_LABELS } from "../../design/labels";
import { landscapeRecording, reading, recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { replay, server } from "../../test/server";

const SLUGS = [...reading.landscapes.keys()]
  .filter((name) => name.startsWith("course-"))
  .map((name) => name.slice("course-".length))
  .sort();
const course = (slug: string) => landscapeRecording("course", slug).body as Course;
const rag = course("rag");

/** Every (course, lesson, level) the recordings hold: the acceptance grid of R5.2. */
const GRID = SLUGS.flatMap((slug) =>
  course(slug).lessons.flatMap((lesson) => lesson.levels.map((level) => ({ slug, lesson, level }))),
);

beforeEach(() => {
  window.localStorage.clear();
});
const WIDTH = window.innerWidth;
afterEach(() => {
  window.innerWidth = WIDTH;
});

describe("Learn lens: every course, lesson and level", () => {
  it("has the four recorded courses", () => {
    expect(SLUGS).toEqual([
      "hyperspectral-image-fusion",
      "rag",
      "text-to-motion-diffusion-model",
      "transformers",
    ]);
    expect(GRID.length).toBe(69);
  });

  it.each(GRID.map((g) => [g.slug, g.lesson.id, g.level.level, g] as const))(
    "%s / %s / %s: labelled blocks, quotes exactly as recorded, gaps shown",
    async (slug, lessonId, level, { lesson, level: content }) => {
      renderRoute(`/l/${slug}?lesson=${lessonId}&level=${level}`);
      const article = await screen.findByRole("article", { name: lesson.title });

      // Background and examples: one labelled block each, in order, text unchanged.
      const blocks = [...article.querySelectorAll("[data-kind]")].filter(
        (el) =>
          el.getAttribute("data-kind") !== "research" && el.getAttribute("data-kind") !== "gap",
      );
      expect(blocks.map((b) => b.getAttribute("data-kind"))).toEqual(
        content.background.map((b) => b.kind),
      );
      blocks.forEach((block, i) => {
        expect(block.firstElementChild?.textContent).toBe(
          CONTENT_LABELS[content.background[i]?.kind ?? "general"].name,
        );
        expect(block.lastElementChild?.textContent).toBe(content.background[i]?.text);
      });

      // What the papers say: every quote's text equals the recording, under the Research label.
      const quotes = [...article.querySelectorAll("[data-kind='research'] blockquote")];
      // Grouped by role (L1), each group keeping the course's order: the same sentences.
      expect(quotes.map((q) => q.textContent)).toEqual(
        groupByRole(content.evidence).flatMap((g) => g.quotes.map((e) => e.text)),
      );
      expect(quotes).toHaveLength(content.evidence.length);

      // A level the papers do not cover is a Gap block, never filled in.
      const gap = article.querySelector("[data-kind='gap']");
      if (content.gap) {
        expect(gap?.textContent).toContain("The stored papers do not cover this level.");
        if (lesson.gap_note !== null) expect(gap?.textContent).toContain(lesson.gap_note);
      } else {
        expect(gap).toBeNull();
      }
      if (!lesson.searched) {
        expect(article.textContent).toContain("does not search the stored papers");
        expect(quotes).toHaveLength(0);
      }
    },
  );
});

describe("Learn lens", () => {
  it("opens on the first lesson, with the course notice always shown", async () => {
    renderRoute("/l/rag");
    const first = rag.lessons[0];
    expect(await screen.findByRole("article", { name: first?.title })).toBeVisible();
    expect(screen.getByRole("note", { name: "About this course" })).toHaveTextContent(rag.notice);
    expect(
      screen.getByText(`0 of ${String(rag.lessons.length)} lessons marked done`, { exact: false }),
    ).toBeVisible();
    // The level defaults to beginner and the path marks the open lesson.
    const levels = screen.getByRole("group", { name: "Reading level" });
    expect(within(levels).getByRole("link", { name: "Beginner" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    const path = screen.getByRole("navigation", { name: "Lessons" });
    expect(within(path).getAllByRole("link")).toHaveLength(rag.lessons.length);
    expect(within(path).getByRole("link", { current: "step" })).toHaveTextContent(
      first?.title ?? "",
    );
  });

  it("names what a lesson builds on and links levels and lessons through the address", async () => {
    const user = userEvent.setup();
    const retrieval = rag.lessons.find((l) => l.id === "retrieval");
    if (retrieval === undefined) throw new Error("rag has no retrieval lesson");
    const { router } = renderRoute("/l/rag?lesson=retrieval&year=2024");
    const article = await screen.findByRole("article", { name: retrieval.title });
    for (const need of retrieval.needs) {
      const title = rag.lessons.find((l) => l.id === need)?.title ?? "";
      expect(within(article).getByRole("link", { name: title })).toHaveAttribute(
        "href",
        `/l/rag?year=2024&lesson=${need}`,
      );
    }
    await user.click(within(article).getByRole("link", { name: "Technical" }));
    expect(router.state.location.search).toBe("?year=2024&lesson=retrieval&level=technical");
    // Next keeps the level; the new lesson's title takes focus.
    const next = rag.lessons[rag.lessons.indexOf(retrieval) + 1];
    // jsdom drops the spoken separator of the hidden "Next lesson: " prefix, so match the text.
    const step = screen.getByRole("navigation", { name: "Lesson by lesson" });
    const nextLink = within(step)
      .getAllByRole("link")
      .find((a) => a.textContent === `Next lesson: ${next?.title ?? ""}`);
    if (nextLink === undefined) throw new Error("no next-lesson link");
    await user.click(nextLink);
    expect(router.state.location.search).toBe(
      `?year=2024&lesson=${next?.id ?? ""}&level=technical`,
    );
    const heading = await screen.findByRole("heading", { level: 3, name: next?.title });
    await waitFor(() => {
      expect(heading).toHaveFocus();
    });
  });

  it("ignores an unknown lesson id and never echoes it", async () => {
    renderRoute("/l/rag?lesson=no-such-lesson");
    expect(await screen.findByRole("article", { name: rag.lessons[0]?.title })).toBeVisible();
    expect(document.body.textContent).not.toContain("no-such-lesson");
  });

  it("marks a lesson done, keeps it in this browser, and resumes at the next one", async () => {
    const user = userEvent.setup();
    const view = renderRoute("/l/rag");
    const first = rag.lessons[0];
    await screen.findByRole("article", { name: first?.title });
    const toggle = screen.getByRole("button", { name: "Lesson done" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    // The page does not move when a lesson is marked done.
    expect(screen.getByRole("article", { name: first?.title })).toBeVisible();
    expect(screen.getByText("1 of 11 lessons marked done", { exact: false })).toBeVisible();
    expect(screen.getByText("saved in this browser only", { exact: false })).toBeVisible();
    expect(JSON.parse(window.localStorage.getItem("novara:learn:v1:rag") ?? "{}")).toEqual({
      done: [first?.id],
    });
    view.unmount();
    // A new visit opens at the first lesson not done whose prerequisites are.
    renderRoute("/l/rag");
    expect(await screen.findByRole("article", { name: rag.lessons[1]?.title })).toBeVisible();
  });

  it("still works when the browser refuses storage, and says so", async () => {
    const user = userEvent.setup();
    const blocked = vi
      .spyOn(Object.getPrototypeOf(window.localStorage) as Storage, "setItem")
      .mockImplementation(() => {
        throw new DOMException("blocked", "SecurityError");
      });
    try {
      renderRoute("/l/transformers");
      await screen.findByRole("article");
      // Said before anything is saved, not only after a write fails.
      expect(screen.getByText("lasts for this visit only", { exact: false })).toBeVisible();
      await user.click(screen.getByRole("button", { name: "Lesson done" }));
      expect(screen.getByRole("button", { name: "Lesson done" })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      expect(screen.getByText("lasts for this visit only", { exact: false })).toBeVisible();
    } finally {
      blocked.mockRestore();
    }
  });

  it("opens a finished course at its first lesson, with the whole path", async () => {
    window.localStorage.setItem(
      "novara:learn:v1:rag",
      JSON.stringify({ done: rag.lessons.map((l) => l.id) }),
    );
    renderRoute("/l/rag");
    expect(await screen.findByRole("article", { name: rag.lessons[0]?.title })).toBeVisible();
    expect(
      within(screen.getByRole("navigation", { name: "Lessons" })).getAllByRole("link"),
    ).toHaveLength(rag.lessons.length);
    expect(screen.getByText("11 of 11 lessons marked done", { exact: false })).toBeVisible();
  });

  it("opens the new course when the topic changes inside the workspace", async () => {
    const { router } = renderRoute("/l/rag");
    await screen.findByRole("article", { name: rag.lessons[0]?.title });
    await router.navigate("/l/transformers");
    const transformers = course("transformers");
    expect(
      await screen.findByRole("article", { name: transformers.lessons[0]?.title }),
    ).toBeVisible();
    expect(document.body.textContent).not.toContain("This course has no lessons");
  });

  it("says when the course belongs to another version than the one requested", async () => {
    renderRoute(`/l/rag?v=${String((rag.landscape_version ?? 0) + 5)}`);
    expect(
      await screen.findByText(/This course was built with version \d+ of the landscape/),
    ).toBeVisible();
  });

  it("ignores a stored record that is not progress", async () => {
    window.localStorage.setItem("novara:learn:v1:rag", '{"done":["<b>",42,"what"]}');
    renderRoute("/l/rag");
    await screen.findByRole("article");
    expect(screen.getByText("1 of 11 lessons marked done", { exact: false })).toBeVisible();
  });

  it("checks an answer against the primer and explains it", async () => {
    const user = userEvent.setup();
    const lesson = rag.lessons.find((l) => l.check !== null);
    const check = lesson?.check;
    if (lesson === undefined || check === null || check === undefined) throw new Error("no check");
    renderRoute(`/l/rag?lesson=${lesson.id}`);
    const group = await screen.findByRole("group", { name: check.question });
    const wrong = check.options.findIndex((_, i) => i !== check.answer);
    await user.click(within(group).getByRole("radio", { name: check.options[wrong] }));
    await user.click(screen.getByRole("button", { name: "Check answer" }));
    expect(
      await screen.findByText(`Not quite. The answer is: ${check.options[check.answer] ?? ""}`),
    ).toBeVisible();
    expect(screen.getByText(check.why)).toBeVisible();
    await user.click(within(group).getByRole("radio", { name: check.options[check.answer] }));
    await user.click(screen.getByRole("button", { name: "Check answer" }));
    expect(await screen.findByText("Right.")).toBeVisible();
  });

  it.each([
    ["404", recorded.courseNotFound],
    ["410", recorded.courseUnavailable],
  ] as const)("shows a %s course as the API's fixed sentence", async (_, response) => {
    server.use(http.get("*/api/landscapes/rag/course", () => replay(response)));
    renderRoute("/l/rag");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent((response.body as { detail: string }).detail);
  });
});

describe("quote cards and the Inspector", () => {
  const lesson = rag.lessons.find((l) => l.levels.some((v) => v.evidence.some((e) => !e.on_map)));
  const evidence = lesson?.levels.flatMap((v) => v.evidence).find((e) => !e.on_map);
  const level = lesson?.levels.find((v) => v.evidence.includes(evidence as never))?.level;

  it("opens a quoted paper that is not on the map, with the quoted sentence highlighted", async () => {
    if (lesson === undefined || evidence === undefined || level === undefined)
      throw new Error("no quote");
    const user = userEvent.setup();
    const { router } = renderRoute(`/l/rag?lesson=${lesson.id}&level=${level}`);
    const article = await screen.findByRole("article", { name: lesson.title });
    const card = [...within(article).getAllByRole("figure")].find(
      (f) => f.querySelector("blockquote")?.textContent === evidence.text,
    );
    if (card === undefined) throw new Error("the quote is not shown");
    expect(card).toHaveTextContent("Stored, not on the map");
    expect(
      within(card).getByRole("link", {
        name: `arXiv page, ${evidence.title} (opens in a new tab)`,
      }),
    ).toHaveAttribute("href", `https://arxiv.org/abs/${evidence.paper_id}`);
    await user.click(
      within(card).getByRole("button", { name: `Read it in its abstract: ${evidence.title}` }),
    );
    expect(router.state.location.search).toContain(
      `paper=${evidence.paper_id}&span=${String(evidence.char_start)}-${String(evidence.char_end)}`,
    );
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(await within(inspector).findByRole("heading", { name: evidence.title })).toBeVisible();
    expect(within(inspector).getByText(/stored, not on the map/)).toBeVisible();
    const mark = await waitFor(() => {
      const found = inspector.querySelector("mark");
      if (found === null) throw new Error("no highlight yet");
      return found;
    });
    expect(mark.textContent).toBe(evidence.text);
  });

  it("highlights nothing for a sentence the course does not quote", async () => {
    if (evidence === undefined) throw new Error("no quote");
    renderRoute(`/l/rag?paper=${evidence.paper_id}&span=0-5`);
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(
      await within(inspector).findByText(
        "The address names a sentence the course does not quote, so nothing is highlighted.",
      ),
    ).toBeVisible();
    expect(inspector.querySelector("mark")).toBeNull();
  });

  it("says when the paper cannot be loaded", async () => {
    if (evidence === undefined) throw new Error("no quote");
    server.use(
      http.get(`*/api/papers/${evidence.paper_id}`, () => replay(recorded.paperInvalidId)),
    );
    renderRoute(`/l/rag?paper=${evidence.paper_id}`);
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(await within(inspector).findByRole("alert")).toHaveTextContent(
      (recorded.paperInvalidId.body as { detail: string }).detail,
    );
  });
});

describe("on a phone", () => {
  it("keeps the lesson path in a collapsed list above the lesson", async () => {
    window.innerWidth = 390;
    const user = userEvent.setup();
    renderRoute("/l/rag");
    await screen.findByRole("article");
    const summary = screen.getByText(`All lessons (0 of ${String(rag.lessons.length)} done)`);
    const details = summary.closest("details");
    expect(details).not.toHaveAttribute("open");
    await user.click(summary);
    expect(details).toHaveAttribute("open");
    expect(within(details as HTMLElement).getAllByRole("link")).toHaveLength(rag.lessons.length);
  });
});
