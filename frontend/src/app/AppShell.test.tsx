import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { recorded } from "../test/fixtures";
import { renderRoute } from "../test/render";
import { replay, server } from "../test/server";

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  window.localStorage.clear();
});

describe("generation badge (from /api/health only)", () => {
  async function badge() {
    return await screen.findByRole("link", { name: /builds|worker|status unknown/i });
  }

  it("says builds are paused for the recorded Development Mode health", async () => {
    renderRoute("/");
    const b = await screen.findByRole("link", { name: "Builds paused" });
    expect(b).toHaveAttribute("data-badge", "paused");
    expect(b).toHaveAttribute("href", "/status");
  });

  it("says builds are available when the API says so", async () => {
    server.use(http.get("*/api/health", () => replay(recorded.healthAvailable)));
    renderRoute("/");
    expect(await screen.findByRole("link", { name: "Builds available" })).toHaveAttribute(
      "data-badge",
      "available",
    );
  });

  it("says the worker is unavailable for that reason, not paused", async () => {
    server.use(http.get("*/api/health", () => replay(recorded.healthWorkerStopped)));
    renderRoute("/");
    expect(await screen.findByRole("link", { name: "Worker unavailable" })).toHaveAttribute(
      "data-badge",
      "worker-unavailable",
    );
  });

  it("shows a neutral unknown state, not a crash, when health fails", async () => {
    server.use(http.get("*/api/health", () => HttpResponse.error()));
    renderRoute("/");
    expect(await screen.findByRole("link", { name: "Status unknown" })).toHaveAttribute(
      "data-badge",
      "unknown",
    );
    // The rest of the page is still there.
    expect(screen.getByRole("link", { name: "NOVARA home" })).toBeVisible();
    expect((await badge()).textContent).toBe("Status unknown");
  });

  it("is checking before health answers", () => {
    renderRoute("/");
    expect(screen.getByRole("link", { name: "Checking status" })).toBeVisible();
  });
});

describe("theme switch", () => {
  it("sets data-theme and remembers the choice", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    await user.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem("novara-theme")).toBe("dark");
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "Light theme" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    await user.click(screen.getByRole("button", { name: "Match system theme" }));
    expect(document.documentElement).not.toHaveAttribute("data-theme");
  });

  it("starts from the stored preference", () => {
    window.localStorage.setItem("novara-theme", "dark");
    renderRoute("/");
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("still switches for this visit when storage throws", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    const user = userEvent.setup();
    renderRoute("/");
    expect(screen.getByRole("button", { name: "Match system theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  });
});

describe("command palette", () => {
  it("opens with Ctrl+K, lists landscapes and pages, and Escape closes it", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Jump to" });
    for (const t of recorded.topics.body) {
      expect(
        await within(dialog).findByRole("option", { name: new RegExp(t.topic) }),
      ).toBeVisible();
    }
    expect(within(dialog).getByRole("option", { name: "Status" })).toBeVisible();
    // No workspace is open, so there are no lens entries.
    expect(within(dialog).queryByRole("option", { name: "Timeline" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("also opens with Cmd+K and from the app bar button", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    await user.keyboard("{Meta>}k{/Meta}");
    expect(await screen.findByRole("dialog", { name: "Jump to" })).toBeVisible();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /Jump to/ }));
    expect(await screen.findByRole("dialog", { name: "Jump to" })).toBeVisible();
  });

  it("navigates to a landscape with the keyboard only", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Jump to" });
    await within(dialog).findByRole("option", { name: /transformers/ });
    await user.keyboard("transformers");
    await waitFor(() => {
      expect(within(dialog).getByRole("option", { selected: true })).toHaveTextContent(
        "transformers",
      );
    });
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/l/transformers");
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("lists the lenses of the open workspace and keeps the view state when jumping", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/l/rag?year=2024");
    await screen.findByRole("heading", { level: 1, name: "rag" });
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Jump to" });
    expect(within(dialog).getAllByRole("option").length).toBeGreaterThanOrEqual(8 + 2);
    await user.click(within(dialog).getByRole("option", { name: "Timeline" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/l/rag/timeline");
    });
    expect(router.state.location.search).toBe("?year=2024");
  });

  it("says so when the landscapes cannot load", async () => {
    server.use(http.get("*/api/topics", () => HttpResponse.error()));
    const user = userEvent.setup();
    renderRoute("/status");
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Jump to" });
    expect(
      await within(dialog).findByText("The stored landscapes could not be loaded."),
    ).toBeVisible();
    expect(within(dialog).getByRole("option", { name: "Atlas" })).toBeVisible();
  });

  it("closes on a backdrop press-and-click, but not when a drag started inside", async () => {
    const user = userEvent.setup();
    renderRoute("/status");
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Jump to" });
    const input = within(dialog).getByRole("combobox");
    // Press inside the input, release on the backdrop (a selection drag): stays open.
    fireEvent.pointerDown(input);
    fireEvent.click(dialog);
    expect(screen.getByRole("dialog", { name: "Jump to" })).toBeVisible();
    // Press and release on the backdrop: closes.
    fireEvent.pointerDown(dialog);
    fireEvent.click(dialog);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});
