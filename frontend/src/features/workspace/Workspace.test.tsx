import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { server } from "../../test/server";
import { LENS_INFO } from "./lenses";

const rag = recorded.topics.body.find((t) => t.slug === "rag");
if (rag === undefined) throw new Error("the recorded topics have no rag landscape");

describe("workspace shell", () => {
  it("shows the landscape's context from /api/topics and the lens frame", async () => {
    renderRoute("/l/rag");
    expect(await screen.findByRole("heading", { level: 1, name: rag.topic })).toBeVisible();
    expect(
      screen.getByText(`Version ${String(rag.version)} · ${String(rag.paper_count)} papers`),
    ).toBeVisible();
    expect(screen.getByRole("heading", { level: 2, name: "Overview" })).toBeVisible();
    // The legend rail and lens canvas are in the page; no Inspector without a selection.
    expect(
      screen
        .getAllByRole("complementary", { hidden: true })
        .map((e) => e.getAttribute("aria-label")),
    ).toEqual(["Legend"]);
  });

  it("has a real link for every lens and marks the current one", async () => {
    renderRoute("/l/rag/timeline?year=2024");
    const nav = await screen.findByRole("navigation", { name: "Lenses" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(LENS_INFO.map((l) => l.label));
    expect(within(nav).getByRole("link", { name: "Timeline" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
    // The view state travels with the lens; the default lens has the short address.
    expect(within(nav).getByRole("link", { name: "Overview" })).toHaveAttribute(
      "href",
      "/l/rag?year=2024",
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
    renderRoute("/l/rag?paper=%3Cscript%3Ealert(1)%3C/script%3E&theme=zero&v=-1&year=20");
    await screen.findByRole("heading", { level: 1, name: rag.topic });
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("script");
    expect(
      screen.getByText(`Version ${String(rag.version)} · ${String(rag.paper_count)} papers`),
    ).toBeVisible();
  });

  it("shows an active year filter from the URL and clears it in place", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?year=2024&v=2");
    await user.click(await screen.findByRole("button", { name: "Year 2024, clear filter" }));
    expect(router.state.location.search).toBe("?v=2");
  });

  it("names a requested version that is not the stored current one", async () => {
    renderRoute(`/l/rag?v=${String(rag.version + 5)}`);
    expect(await screen.findByText(`Version ${String(rag.version + 5)} requested`)).toBeVisible();
  });
});

describe("Inspector", () => {
  it("opens from the URL and says what is selected", async () => {
    renderRoute("/l/rag/map?paper=2602.18734");
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(within(inspector).getByRole("heading", { name: "arXiv:2602.18734" })).toBeVisible();
    expect(within(inspector).getByText("Paper")).toBeVisible();
  });

  it.each([
    ["concept=14", "Concept 14"],
    ["theme=3", "Theme 3"],
  ])("shows a %s selection", async (query, title) => {
    renderRoute(`/l/rag?${query}`);
    const inspector = await screen.findByRole("complementary", { name: "Inspector" });
    expect(within(inspector).getByRole("heading", { name: title })).toBeVisible();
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

describe("legend sheet on narrow screens", () => {
  it("opens from its button as a dialog and closes", async () => {
    const user = userEvent.setup();
    renderRoute("/l/rag?year=2024");
    await user.click(await screen.findByRole("button", { name: "Legend" }));
    const sheet = await screen.findByRole("dialog", { name: "Legend" });
    expect(within(sheet).getByText("Year 2024")).toBeVisible();
    await user.click(within(sheet).getByRole("button", { name: "Close legend" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});
