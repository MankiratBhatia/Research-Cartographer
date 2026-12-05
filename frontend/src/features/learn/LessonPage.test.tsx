import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Course, Lesson } from "../../api/types";
import { landscapeRecording } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { FlowDiagram } from "./FlowDiagram";
import { HybridWalkthrough } from "./models/HybridWalkthrough";
import { RankFusion } from "./models/RankFusion";
import { WALKS } from "./models/data";

/**
 * L1: the lesson page's new parts, against the recorded rag course (lesson 7, "retrieval", is
 * the one with every new field) and a lesson without them.
 */
const rag = landscapeRecording("course", "rag").body as Course;
const lesson = (id: string): Lesson => {
  const found = rag.lessons.find((l) => l.id === id);
  if (found === undefined) throw new Error(`rag has no lesson ${id}`);
  return found;
};
const retrieval = lesson("retrieval");

async function open(path: string, title: string) {
  renderRoute(path);
  return screen.findByRole("article", { name: title });
}

describe("lesson page (L1)", () => {
  it("the recording holds lesson 7 with every new field", () => {
    expect(retrieval.idea).not.toBeNull();
    expect(retrieval.levels.every((l) => l.explain.length > 0)).toBe(true);
    expect(retrieval.diagram).not.toBeNull();
    expect(retrieval.models).toEqual(["hybrid-walkthrough", "rank-fusion"]);
    expect(retrieval.try_it?.queries).toHaveLength(4);
  });

  it("shows the idea and the explanation for the chosen level, labelled as primer background", async () => {
    const article = await open("/l/rag?lesson=retrieval&level=technical", retrieval.title);
    const idea = within(article).getByRole("region", { name: "The idea" });
    expect(idea).toHaveTextContent(retrieval.idea ?? "");
    expect(idea.querySelector("[data-label='general']")).toHaveTextContent("General background");
    const technical = retrieval.levels.find((l) => l.level === "technical");
    for (const paragraph of technical?.explain ?? []) {
      expect(within(idea).getByText(paragraph)).toBeVisible();
    }
    const beginner = retrieval.levels.find((l) => l.level === "beginner");
    expect(within(idea).queryByText(beginner?.explain[0] ?? "")).toBeNull();
  });

  it("draws the diagram as one image named by its description", async () => {
    const article = await open("/l/rag?lesson=retrieval", retrieval.title);
    const image = within(article).getByRole("img", { name: retrieval.diagram?.description });
    const titles = (retrieval.diagram?.columns ?? []).flat().map((n) => n.title);
    for (const title of titles) expect(image).toHaveTextContent(title);
  });

  it("shows the try-it lists exactly as recorded and switches questions", async () => {
    const user = userEvent.setup();
    const article = await open("/l/rag?lesson=retrieval", retrieval.title);
    const data = retrieval.try_it;
    if (data === null) throw new Error("no try-it");
    const section = within(article)
      .getByRole("heading", { name: "Try it on this course’s papers" })
      .closest("section");
    if (section === null) throw new Error("no try-it section");
    const panel = (name: string) => within(section).getByRole("group", { name: `${name}: top 5` });

    for (const query of data.queries) {
      await user.click(within(section).getByRole("radio", { name: query.query }));
      expect(within(section).getByRole("radio", { name: query.query })).toHaveAttribute(
        "aria-checked",
        "true",
      );
      expect(within(section).getByRole("status")).toHaveTextContent(
        `share ${String(query.shared)} of their top 5`,
      );
      for (const [name, hits] of [
        ["Keyword", query.keyword],
        ["Meaning", query.meaning],
        ["Both", query.both],
      ] as const) {
        const items = within(panel(name)).getAllByRole("listitem");
        expect(items.map((li) => li.textContent)).toEqual(
          hits.map((h, i) => expect.stringContaining(`${String(i + 1)}. ${h.title}`) as string),
        );
        for (const hit of hits) {
          expect(
            within(panel(name)).getAllByRole("link", {
              name: `${hit.paper_id}, arXiv page of ${hit.title} (opens in a new tab)`,
            })[0],
          ).toHaveAttribute("href", `https://arxiv.org/abs/${hit.paper_id}`);
        }
      }
    }
    expect(section).toHaveTextContent("it does not show which is better");
    expect(section.querySelector("[data-label='app']")).toHaveTextContent("About NOVARA");
  });

  it("groups the level's quotes by role, keeps their text and marks reported numbers", async () => {
    const article = await open("/l/rag?lesson=retrieval&level=technical", retrieval.title);
    const technical = retrieval.levels.find((l) => l.level === "technical");
    const results = technical?.evidence.filter((e) => e.role === "result") ?? [];
    expect(results.length).toBeGreaterThan(0);
    const heading = within(article).getByRole("heading", { name: /What was measured/ });
    expect(heading).toHaveTextContent(String(results.length));
    expect(
      within(article).getByText(/These numbers come from different datasets and setups/),
    ).toBeVisible();
    const withNumbers = results.find((e) => /\d+\.\d+/.test(e.text));
    if (withNumbers === undefined) throw new Error("no result sentence with a number");
    const quote = [...article.querySelectorAll("blockquote")].find(
      (q) => q.textContent === withNumbers.text,
    );
    const marked = [...(quote?.querySelectorAll("span") ?? [])].map((s) => s.textContent);
    expect(marked).toEqual(withNumbers.text.match(/\d+\.\d+%?|\d+%|@\d+/g));
  });

  it("ends with where the lesson's text comes from", async () => {
    const article = await open("/l/rag?lesson=retrieval", retrieval.title);
    const sources = within(article)
      .getByRole("heading", { name: "Where this lesson’s text comes from" })
      .closest("section");
    expect(sources).toHaveTextContent("drafted with an AI assistant and not reviewed yet");
    expect(sources).toHaveTextContent(
      `among ${rag.coverage.sentences.toLocaleString("en-GB")} sentences`,
    );
    expect(sources).toHaveTextContent("A demonstration, not an evaluation.");
    expect(sources).toHaveTextContent("Made-up pages and ranks");
  });

  it("lists the lesson's sections on this page, each link reaching its section", async () => {
    const article = await open("/l/rag?lesson=retrieval", retrieval.title);
    const nav = within(article).getByRole("navigation", { name: "On this page" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => a.textContent)).toEqual([
      "The idea",
      "The idea in a picture",
      "Follow one question through both searches",
      "Try the merge",
      "Try it on this course’s papers",
      "What the papers say",
      "Check your understanding",
      "Where this lesson’s text comes from",
    ]);
    for (const link of links) {
      const target = article.querySelector(link.getAttribute("href") ?? "#none");
      expect(target, link.textContent ?? "").not.toBeNull();
      expect(target?.textContent).toContain(
        link.textContent === "The idea" ? retrieval.idea : link.textContent,
      );
    }
  });

  it("a lesson without the new fields shows none of their sections", async () => {
    const before = lesson("before");
    expect(before.diagram).toBeNull();
    const article = await open("/l/rag?lesson=before", before.title);
    expect(within(article).queryByRole("img")).toBeNull();
    expect(within(article).queryByRole("heading", { name: /Try it/ })).toBeNull();
    expect(within(article).queryByRole("heading", { name: "Try the merge" })).toBeNull();
    expect(article).not.toHaveTextContent("Interactive examples");
    expect(within(article).queryByRole("navigation", { name: "On this page" })).toBeNull();
  });
});

describe("rank fusion model", () => {
  it("asks for a prediction first, then explains and opens the model", async () => {
    const user = userEvent.setup();
    render(<RankFusion />);
    expect(screen.queryByRole("slider")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Page A" }));
    expect(screen.getByRole("status")).toHaveTextContent("Not quite.");
    expect(screen.getByRole("button", { name: "Page B" })).toHaveAttribute("data-state", "right");
    expect(screen.getByRole("button", { name: "Page A" })).toBeDisabled();
    const merged = screen.getByRole("list", { name: "Merged list" });
    const order = () =>
      within(merged)
        .getAllByRole("listitem")
        .map((li) => li.textContent);
    expect(order()[0]).toContain("Page C");
    expect(order().findIndex((t) => t.includes("Page B"))).toBeLessThan(
      order().findIndex((t) => t.includes("Page A")),
    );
    expect(screen.getByText(/Page B comes before page A/)).toBeVisible();
  });

  it("moves the merged order with k, tying A and B at k = 9", async () => {
    const user = userEvent.setup();
    render(<RankFusion />);
    await user.click(screen.getByRole("button", { name: "Show the model without answering" }));
    const slider = screen.getByRole("slider", { name: /k =/ });
    fireEvent.change(slider, { target: { value: "5" } });
    expect(screen.getByText(/Page A comes before page B/)).toBeVisible();
    fireEvent.change(slider, { target: { value: "9" } });
    expect(screen.getByText("At k = 9, pages A and B tie exactly.")).toBeVisible();
    expect(
      screen.getByText(/A: 1\/10 \+ 1\/15 = 0\.1667 · B: 1\/12 \+ 1\/12 = 0\.1667/),
    ).toBeVisible();
  });
});

describe("hybrid walkthrough model", () => {
  it("follows each made-up question through both searches and their merge", async () => {
    const user = userEvent.setup();
    render(<HybridWalkthrough />);
    for (const walk of WALKS) {
      await user.click(screen.getByRole("radio", { name: walk.question }));
      expect(screen.getByText(walk.caption)).toBeVisible();
      const merged = screen.getByRole("list", { name: "Merged, k = 60" });
      const wanted = within(merged).getByText("The page you wanted");
      expect(wanted.closest("li")).toHaveTextContent(/1\/6\d/);
    }
    // The refund question: the wanted page is second after merging, the driver one first.
    await user.click(screen.getByRole("radio", { name: WALKS[0]?.question ?? "" }));
    const rows = within(screen.getByRole("list", { name: "Merged, k = 60" })).getAllByRole(
      "listitem",
    );
    expect(rows[1]).toHaveTextContent("Refund policy for internet orders");
  });
});

describe("flow diagram", () => {
  it("draws every box and hides the connectors from assistive technology", () => {
    const diagram = retrieval.diagram;
    if (diagram === null) throw new Error("no diagram");
    const { container } = render(<FlowDiagram diagram={diagram} />);
    const boxes = diagram.columns.flat();
    for (const node of boxes) {
      expect(screen.getByText(node.title)).toBeInTheDocument();
      if (node.sub !== null) expect(screen.getByText(node.sub)).toBeInTheDocument();
    }
    const svgs = [...container.querySelectorAll("svg")];
    // Two connectors (wide and narrow) between each pair of columns.
    expect(svgs).toHaveLength(2 * (diagram.columns.length - 1));
    expect(svgs.every((s) => s.getAttribute("aria-hidden") === "true")).toBe(true);
  });
});
