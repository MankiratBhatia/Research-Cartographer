import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { describe, expect, it } from "vitest";
import { Inspector } from "./Inspector";
import { useWorkspaceView } from "./useWorkspaceView";

/**
 * No lens has a control that selects something yet (C5 onwards), so the hook is driven through a
 * small harness that stands where a lens will: it calls `select` and `closeInspector` and renders
 * the real Inspector.
 */
function Harness() {
  const view = useWorkspaceView("rag");
  return (
    <div>
      <button
        type="button"
        onClick={() => {
          view.select({ kind: "paper", arxivId: "2602.18734" });
        }}
      >
        open paper
      </button>
      <button
        type="button"
        onClick={() => {
          view.select({ kind: "theme", rank: 2 });
        }}
      >
        open theme
      </button>
      <button
        type="button"
        onClick={() => {
          view.setParams({ year: 2023 });
        }}
      >
        filter year
      </button>
      {view.selection !== null && (
        <Inspector slug="rag" selection={view.selection} onClose={view.closeInspector} />
      )}
    </div>
  );
}

function setup(initial: string) {
  const router = createMemoryRouter([{ path: "/l/:slug/:lens?", element: <Harness /> }], {
    initialEntries: [initial],
  });
  // The Inspector loads a paper's detail (served from the recordings by the test server).
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const where = () => `${router.state.location.pathname}${router.state.location.search}`;
  const back = async () => {
    await act(async () => {
      await router.navigate(-1);
    });
  };
  return { router, where, back };
}

const inspector = () => screen.queryByRole("complementary", { name: "Inspector" });

describe("useWorkspaceView history", () => {
  it("opening the Inspector pushes an entry, and Back closes it", async () => {
    const user = userEvent.setup();
    const { where, back } = setup("/l/rag/papers?year=2024");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    expect(where()).toBe("/l/rag/papers?paper=2602.18734&year=2024");
    expect(inspector()).toBeInTheDocument();
    await back();
    expect(where()).toBe("/l/rag/papers?year=2024");
    expect(inspector()).not.toBeInTheDocument();
  });

  it("switching the selection replaces the entry: one Back still closes", async () => {
    const user = userEvent.setup();
    const { where, back } = setup("/l/rag");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    await user.click(screen.getByRole("button", { name: "open theme" }));
    expect(where()).toBe("/l/rag?theme=2");
    await back();
    expect(where()).toBe("/l/rag");
    expect(inspector()).not.toBeInTheDocument();
  });

  it("the close button undoes the push, so Forward would reopen it", async () => {
    const user = userEvent.setup();
    const { router, where } = setup("/l/rag");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    await user.click(screen.getByRole("button", { name: "Close inspector" }));
    expect(where()).toBe("/l/rag");
    await act(async () => {
      await router.navigate(1);
    });
    expect(where()).toBe("/l/rag?paper=2602.18734");
  });

  it("a link that arrives open closes in place instead of leaving the app", async () => {
    const user = userEvent.setup();
    const { where } = setup("/l/rag?theme=4");
    await user.click(screen.getByRole("button", { name: "Close inspector" }));
    expect(where()).toBe("/l/rag");
  });

  it("Close keeps a filter changed while the Inspector was open (clears in place)", async () => {
    const user = userEvent.setup();
    const { where, router } = setup("/l/rag");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    await user.click(screen.getByRole("button", { name: "filter year" }));
    const before = router.state.historyAction;
    await user.click(screen.getByRole("button", { name: "Close inspector" }));
    expect(where()).toBe("/l/rag?year=2023");
    expect(before).toBe("REPLACE");
    expect(router.state.historyAction).toBe("REPLACE");
    expect(inspector()).not.toBeInTheDocument();
  });

  it("Close still undoes the push when the filters match those at open time", async () => {
    const user = userEvent.setup();
    const { where, router } = setup("/l/rag?year=2023");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    await user.click(screen.getByRole("button", { name: "Close inspector" }));
    expect(where()).toBe("/l/rag?year=2023");
    expect(router.state.historyAction).toBe("POP");
  });

  it("filter changes replace the entry; browser Back still returns to before the open", async () => {
    const user = userEvent.setup();
    const { where, back } = setup("/l/rag");
    await user.click(screen.getByRole("button", { name: "open paper" }));
    await user.click(screen.getByRole("button", { name: "filter year" }));
    expect(where()).toBe("/l/rag?paper=2602.18734&year=2023");
    await back();
    expect(where()).toBe("/l/rag");
  });
});
