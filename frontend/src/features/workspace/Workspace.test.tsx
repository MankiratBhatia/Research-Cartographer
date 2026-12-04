import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";
import type { Landscape } from "../../api/types";
import { landscapeRecording, recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { replay, server } from "../../test/server";
import { LENS_INFO } from "./lenses";

const rag = recorded.topics.body.find((t) => t.slug === "rag");
if (rag === undefined) throw new Error("the recorded topics have no rag landscape");
const ragDoc = landscapeRecording("landscape", "rag").body as Landscape;
const ragThemes = [...ragDoc.themes].sort((a, b) => a.rank - b.rank);

const WIDTH = window.innerWidth;
afterEach(() => {
  window.innerWidth = WIDTH;
});

describe("workspace shell", () => {
  it("shows the landscape's context, opens on Learn, and has the rail", async () => {
    renderRoute("/l/rag");
    expect(await screen.findByRole("heading", { level: 1, name: rag.topic })).toBeVisible();
    // From /api/topics at once, then from the landscape document when it arrives.
    expect(
      await screen.findByText(
        `Version ${String(rag.version)} · ${String(rag.paper_count)} papers · ${String(
          ragThemes.length,
        )} themes · 2022–2026`,
      ),
    ).toBeVisible();
    expect(screen.getByRole("heading", { level: 2, name: "Learn" })).toBeVisible();
    // The rail and the lens canvas are in the page; no Inspector without a selection.
    expect(screen.getAllByRole("complementary").map((e) => e.getAttribute("aria-label"))).toEqual([
      "Workspace rail",
    ]);
  });

  it("has a real link for every lens, grouped by stage, and marks the current one", async () => {
    renderRoute("/l/rag/timeline?year=2024");
    const nav = await screen.findByRole("navigation", { name: "Lenses" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(LENS_INFO.map((l) => l.label));
    expect(
      within(nav)
        .getAllByRole("heading")
        .map((h) => h.textContent),
    ).toEqual(["Understand", "Connect", "Explore"]);
    expect(within(nav).getByRole("link", { name: "Timeline" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
    // The view state travels with the lens; the default lens (Learn) has the short address.
    expect(within(nav).getByRole("link", { name: "Learn" })).toHaveAttribute(
      "href",
      "/l/rag?year=2024",
    );
    expect(within(nav).getByRole("link", { name: "Overview" })).toHaveAttribute(
      "href",
      "/l/rag/overview?year=2024",
    );
    expect(within(nav).getByRole("link", { name: "Papers" })).toHaveAttribute(
      "href",
      "/l/rag/papers?year=2024",
    );
  });

  it("switches lens by keyboard-activated link", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag");
    await user.click(await screen.findByRole("link", { name: "Themes" }));
    expect(router.state.location.pathname).toBe("/l/rag/themes");
    expect(await screen.findByRole("heading", { level: 2, name: "Themes" })).toBeVisible();
  });

  it("lists the themes in the rail, shortened, with counts, and opens one", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag/map?year=2024");
    const themes = await screen.findByRole("region", { name: "Themes" });
    const buttons = await within(themes).findAllByRole("button");
    expect(buttons).toHaveLength(ragThemes.length);
    const first = ragThemes[0];
    if (first === undefined) throw new Error("rag has no themes");
    const count = ragDoc.papers.filter((p) => p.theme_id === first.id).length;
    // Every rag theme is a fallback "retrieval-augmented generation & …": the rail drops that.
    // The name is the visible text plus screen-reader-only separators (browsers read "BM25, 5
    // papers"; jsdom's name calculation drops the spaces, so the text is checked here and the
    // name in the browser tests).
    expect(buttons[0]?.textContent).toBe(
      `${first.title.replace("retrieval-augmented generation & ", "")}, ${String(count)} papers`,
    );
    expect(buttons[0]).toHaveAttribute("title", first.title);
    await user.click(buttons[0] as HTMLElement);
    expect(router.state.location.search).toBe("?theme=1&year=2024");
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(within(inspector).getByRole("heading", { name: first.title })).toBeVisible();
    expect(within(themes).getAllByRole("button")[0]).toHaveAttribute("aria-pressed", "true");
  });

  it("says when the landscape document cannot be loaded, and retries", async () => {
    server.use(http.get("*/api/landscapes/rag", () => HttpResponse.error()));
    renderRoute("/l/rag");
    const themes = await screen.findByRole("region", { name: "Themes" });
    const alert = await within(themes).findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.resetHandlers();
    await userEvent.setup().click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await within(themes).findAllByRole("button")).toHaveLength(ragThemes.length);
  });

  it("shows the not-found page for an unknown lens, without echoing it or fetching", async () => {
    renderRoute("/l/rag/%3Cb%3Ebogus");
    expect(await screen.findByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
    expect(document.body.textContent).not.toContain("bogus");
  });

  it("shows a fixed not-found state for a landscape that is not stored", async () => {
    renderRoute("/l/no-such-topic");
    expect(
      await screen.findByRole("heading", { name: "No stored landscape matches this address" }),
    ).toBeVisible();
    expect(document.body.textContent).not.toContain("no-such-topic");
  });

  it("explains a topics failure with a retry", async () => {
    server.use(http.get("*/api/topics", () => HttpResponse.error()));
    renderRoute("/l/rag");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.use(http.get("*/api/topics", () => HttpResponse.json(recorded.topics.body)));
    await userEvent.setup().click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: rag.topic })).toBeVisible();
  });

  it("drops invalid parameters and never echoes them", async () => {
    renderRoute(
      "/l/rag?paper=%3Cscript%3Ealert(1)%3C/script%3E&theme=zero&v=-1&year=20&lesson=%3Cb%3E&level=x&step=0",
    );
    await screen.findByRole("heading", { level: 1, name: rag.topic });
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("script");
    expect(document.body.textContent).not.toContain("<b>");
    expect(
      await screen.findByText(new RegExp(`^Version ${String(rag.version)} · 40 papers`)),
    ).toBeVisible();
  });

  it("shows an active year filter from the URL and clears it in place", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?year=2024&v=2");
    await user.click(await screen.findByRole("button", { name: "Year 2024, clear filter" }));
    expect(router.state.location.search).toBe("?v=2");
  });

  it("names a requested version that is not the stored current one, and asks for it", async () => {
    const asked: string[] = [];
    server.use(
      http.get("*/api/landscapes/rag", ({ request }) => {
        asked.push(new URL(request.url).search);
        return replay(recorded.landscapeNotFound);
      }),
    );
    renderRoute(`/l/rag?v=${String(rag.version + 5)}`);
    expect(await screen.findByText(`Version ${String(rag.version + 5)} requested`)).toBeVisible();
    await waitFor(() => {
      expect(asked).toContain(`?version=${String(rag.version + 5)}`);
    });
    expect(await screen.findByRole("alert")).toBeVisible();
  });
});

describe("Inspector", () => {
  it("opens from the URL and names the paper from the landscape document", async () => {
    renderRoute("/l/rag/map?paper=2602.18734");
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    const title = ragDoc.papers.find((p) => p.paper_id === "2602.18734")?.title ?? "";
    expect(await within(inspector).findByRole("heading", { name: title })).toBeVisible();
    expect(
      await within(inspector).findByText("Paper · arXiv:2602.18734 · on the map"),
    ).toBeVisible();
  });

  it("names a concept and a theme from the document, and an unknown id by its number", async () => {
    const theme = ragThemes[2];
    const conceptId = theme?.concept_ids[0] ?? -1;
    const cases: [string, string][] = [
      [`concept=${String(conceptId)}`, theme?.concept_labels[0] ?? ""],
      ["theme=3", theme?.title ?? ""],
      ["concept=999999", "Concept 999999"],
      ["theme=99", "Theme 99"],
    ];
    for (const [query, title] of cases) {
      const view = renderRoute(`/l/rag?${query}`);
      const inspector = await screen.findByRole("complementary", { name: "Inspector" });
      expect(await within(inspector).findByRole("heading", { name: title })).toBeVisible();
      view.unmount();
    }
  });

  it("takes focus on open and closes with its button, keeping other parameters", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?paper=2602.18734&year=2024");
    const close = await screen.findByRole("button", { name: "Close inspector" });
    expect(close).toHaveFocus();
    await user.click(close);
    await waitFor(() => {
      expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
    });
    expect(router.state.location.search).toBe("?year=2024");
  });

  it("closes with Escape, but not while a dialog is open", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?theme=2");
    await screen.findByRole("complementary", { name: "Inspector" });
    await user.keyboard("{Control>}k{/Control}");
    await screen.findByRole("dialog", { name: "Jump to" });
    await user.keyboard("{Escape}");
    // The first Escape closed the palette only.
    expect(router.state.location.search).toBe("?theme=2");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(router.state.location.search).toBe("");
    });
  });
});

describe("on a phone", () => {
  it("puts the lenses under the header and the key in a sheet", async () => {
    window.innerWidth = 390;
    const user = userEvent.setup();
    renderRoute("/l/rag?year=2024");
    await screen.findByRole("heading", { level: 1, name: rag.topic });
    expect(screen.queryByRole("complementary", { name: "Workspace rail" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("navigation", { name: "Lenses" })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Themes and filters" }));
    const sheet = await screen.findByRole("dialog", { name: "Themes and filters" });
    expect(within(sheet).getByText("Year 2024")).toBeVisible();
    await user.click(within(sheet).getByRole("button", { name: "Close themes and filters" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("shows the Inspector as a modal sheet that closes with Escape", async () => {
    window.innerWidth = 390;
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?theme=2&year=2024");
    const sheet = await screen.findByRole("dialog", { name: "Inspector" });
    expect(within(sheet).getByRole("button", { name: "Close inspector" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(router.state.location.search).toBe("?year=2024");
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
