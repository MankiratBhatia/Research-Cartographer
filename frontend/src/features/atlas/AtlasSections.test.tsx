import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { build, landscapeRecording } from "../../test/fixtures";
import { pageMarkup } from "../../test/dom";
import { renderRoute } from "../../test/render";
import { recordedHandler, replay, server } from "../../test/server";
import type { Landscape } from "../../api/types";

afterEach(() => {
  vi.useRealTimers();
});

const HYPER = "hyperspectral image fusion";
const MOTION = "text-to-motion diffusion model";

async function registerTopics(): Promise<string[]> {
  const list = await screen.findByRole("list", { name: "Stored landscapes" });
  return Array.from(list.children).map(
    (row) => within(row as HTMLElement).getAllByRole("link")[0]?.textContent ?? "",
  );
}

function plate() {
  return screen.findByRole("region", { name: /^(rag|transformers|hyperspectral|text-to)/ });
}

function doc(slug: string): Landscape {
  return landscapeRecording("landscape", slug).body as Landscape;
}

describe("Atlas: featured plate", () => {
  it("features the largest, newest landscape when this browser has opened none", async () => {
    renderRoute("/");
    const region = await plate();
    expect(within(region).getByRole("heading", { level: 2, name: "rag" })).toBeVisible();
    expect(region).toHaveTextContent("Largest landscape");
    // The readout comes from the recorded document.
    const rag = doc("rag");
    expect(await within(region).findByText("usable")).toBeVisible();
    expect(within(region).getByText("usable").nextElementSibling).toHaveTextContent(
      String(rag.papers.filter((p) => p.usable).length),
    );
    expect(within(region).getByText("years").nextElementSibling).toHaveTextContent("2022–2026");
    expect(within(region).getByText("open problems").nextElementSibling).toHaveTextContent(
      String(rag.open_problems.length),
    );
    // The API's own coverage statement, and the rule-built note (every label is a fallback).
    expect(within(region).getByText(String(rag.coverage?.statement))).toBeVisible();
    expect(region).toHaveTextContent(
      /theme names and overview are built by rule; no model wrote them/,
    );
    // The course text is not the papers': say so beside the way into it.
    expect(region).toHaveTextContent(/drafted with an AI assistant and not yet reviewed/);
  });

  it("features the landscape this browser opened last, and its ways in lead to the workspace", async () => {
    localStorage.setItem(
      "novara:recent:v1",
      JSON.stringify({ opened: [{ slug: "transformers", at: 1 }] }),
    );
    renderRoute("/");
    const region = await plate();
    expect(within(region).getByRole("heading", { level: 2, name: "transformers" })).toBeVisible();
    expect(region).toHaveTextContent("Last opened in this browser");
    expect(
      within(region).getByRole("link", { name: "Start learning: transformers" }),
    ).toHaveAttribute("href", "/l/transformers");
    expect(
      within(region).getByRole("link", { name: "Tour the field: transformers" }),
    ).toHaveAttribute("href", "/l/transformers/tour");
    expect(
      within(region).getByRole("link", { name: "Open the map: transformers" }),
    ).toHaveAttribute("href", "/l/transformers/map");
  });

  it("says Continue learning once a lesson is marked done in this browser", async () => {
    localStorage.setItem("novara:learn:v1:rag", JSON.stringify({ done: ["retrieval"] }));
    renderRoute("/");
    const region = await plate();
    expect(within(region).getByRole("link", { name: "Continue learning: rag" })).toBeVisible();
  });

  it("ignores a stored history entry that is malformed or no longer stored", async () => {
    localStorage.setItem(
      "novara:recent:v1",
      JSON.stringify({
        opened: [
          { slug: "<b>x</b>", at: 1 },
          { slug: "gone-topic", at: 2 },
        ],
      }),
    );
    renderRoute("/");
    expect(within(await plate()).getByRole("heading", { level: 2, name: "rag" })).toBeVisible();
    expect(pageMarkup()).not.toContain("&lt;b&gt;");
    expect(screen.queryByText("gone-topic")).not.toBeInTheDocument();
  });

  it("opening a landscape records it, so the Atlas features it next", async () => {
    const first = renderRoute("/l/hyperspectral-image-fusion");
    await screen.findByRole("heading", { level: 1, name: HYPER });
    first.unmount();
    renderRoute("/");
    const region = await plate();
    expect(within(region).getByRole("heading", { level: 2, name: HYPER })).toBeVisible();
    const work = screen.getByRole("region", { name: "Your work" });
    expect(within(work).getByRole("link", { name: HYPER })).toHaveAttribute(
      "href",
      "/l/hyperspectral-image-fusion",
    );
  });

  it("a document that fails keeps its row and the page, with a retry", async () => {
    let calls = 0;
    server.use(
      http.get("*/api/landscapes/rag", () => {
        calls += 1;
        return calls === 1 ? HttpResponse.error() : replay(landscapeRecording("landscape", "rag"));
      }),
    );
    const user = userEvent.setup();
    renderRoute("/");
    const region = await plate();
    const alert = await within(region).findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    // The other landscapes are untouched.
    expect(await registerTopics()).toHaveLength(4);
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await within(region).findByText("usable")).toBeVisible();
  });
});

describe("Atlas: register", () => {
  it("sorts by the address: recent by default, then size, oldest first and name", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    expect(await registerTopics()).toEqual(["rag", "transformers", MOTION, HYPER]);

    const sorter = screen.getByRole("navigation", { name: "Sort the landscapes" });
    expect(within(sorter).getByRole("link", { name: "Recent" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    await user.click(within(sorter).getByRole("link", { name: "Size" }));
    expect(router.state.location.search).toBe("?sort=size");
    expect(await registerTopics()).toEqual([HYPER, "rag", "transformers", MOTION]);

    await user.click(within(sorter).getByRole("link", { name: "Oldest first" }));
    // Needs each document's years; all four are recorded.
    await vi.waitFor(async () => {
      expect(await registerTopics()).toEqual(["transformers", HYPER, "rag", MOTION]);
    });

    await user.click(within(sorter).getByRole("link", { name: "Name" }));
    expect(await registerTopics()).toEqual([HYPER, "rag", MOTION, "transformers"]);
  });

  it("an unknown sort in the address is the default, never echoed", async () => {
    renderRoute("/?sort=%3Cscript%3E");
    expect(await registerTopics()).toEqual(["rag", "transformers", MOTION, HYPER]);
    expect(pageMarkup()).not.toContain("script&gt;");
  });

  it("flags the small landscape and states usable papers and open problems from its document", async () => {
    renderRoute("/");
    const list = await screen.findByRole("list", { name: "Stored landscapes" });
    const rows = Array.from(list.children) as HTMLElement[];
    const motion = rows.find((r) => within(r).queryByRole("link", { name: MOTION }));
    expect(motion).toBeDefined();
    expect(motion).toHaveTextContent("Small landscape: 6 papers");
    expect(await within(motion as HTMLElement).findByText("6 of 6 usable")).toBeVisible();
    expect(within(motion as HTMLElement).getByText("1 open problem")).toBeVisible();
    const rag = rows.find((r) => within(r).queryByRole("link", { name: "rag" }));
    expect(rag).not.toHaveTextContent("Small landscape");
    // Every recorded theme name is a fallback, and each row says so.
    for (const row of rows) expect(row).toHaveTextContent("names built by rule");
  });
});

describe("Atlas: open problems across maps", () => {
  it("lists every landscape's open problems as quotes, filterable by landscape in the address", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    const section = await screen.findByRole("region", {
      name: "What the papers say they cannot do",
    });
    // 5 + 5 + 5 + 1 recorded open problems.
    const total = 16;
    await vi.waitFor(() => {
      expect(within(section).getAllByRole("listitem")).toHaveLength(total);
    });
    const filters = within(section).getByRole("navigation", { name: "Show open problems from" });
    expect(within(filters).getByRole("link", { name: `All ${String(total)}` })).toHaveAttribute(
      "aria-current",
      "true",
    );

    await user.click(within(filters).getByRole("link", { name: `${MOTION} 1` }));
    expect(router.state.location.search).toBe("?problems=text-to-motion-diffusion-model");
    const items = within(section).getAllByRole("listitem");
    expect(items).toHaveLength(1);
    const problem = doc("text-to-motion-diffusion-model").open_problems[0];
    // The representative member's words, exactly as recorded, labelled Research.
    expect(items[0]).toHaveTextContent("Research");
    expect(
      within(items[0] as HTMLElement).getByText(problem?.representative.quote ?? "x"),
    ).toBeVisible();
    expect(
      within(items[0] as HTMLElement).getByRole("link", {
        name: `arXiv:${problem?.representative.paper_id ?? ""}, open the paper in ${MOTION}`,
      }),
    ).toHaveAttribute(
      "href",
      `/l/text-to-motion-diffusion-model/problems?paper=${problem?.representative.paper_id ?? ""}`,
    );
  });

  it("an unknown landscape in ?problems= shows them all", async () => {
    renderRoute("/?problems=not-stored");
    const section = await screen.findByRole("region", {
      name: "What the papers say they cannot do",
    });
    await vi.waitFor(() => {
      expect(within(section).getAllByRole("listitem")).toHaveLength(16);
    });
  });
});

describe("Atlas: your work", () => {
  it("is empty and says it stays in this browser", async () => {
    renderRoute("/");
    const work = await screen.findByRole("region", { name: "Your work" });
    expect(work).toHaveTextContent("Kept in this browser only; nothing leaves it.");
    expect(work).toHaveTextContent("The landscapes you open appear here.");
    expect(work).toHaveTextContent("Mark a lesson done in a course");
  });

  it("lists lessons marked done per landscape", async () => {
    localStorage.setItem(
      "novara:learn:v1:transformers",
      JSON.stringify({ done: ["attention", "encoder"] }),
    );
    renderRoute("/");
    const work = await screen.findByRole("region", { name: "Your work" });
    expect(within(work).getByRole("link", { name: "transformers" })).toHaveAttribute(
      "href",
      "/l/transformers",
    );
    expect(work).toHaveTextContent("2 lessons marked done");
  });
});

describe("Atlas: storage refused", () => {
  it("keeps this visit's history and progress, and says it lasts for this visit only", async () => {
    const blocked = vi
      .spyOn(Object.getPrototypeOf(window.localStorage) as Storage, "setItem")
      .mockImplementation(() => {
        throw new DOMException("blocked", "SecurityError");
      });
    try {
      const user = userEvent.setup();
      const first = renderRoute("/l/transformers");
      await screen.findByRole("article");
      await user.click(screen.getByRole("button", { name: "Lesson done" }));
      first.unmount();

      renderRoute("/");
      const region = await plate();
      expect(within(region).getByRole("heading", { level: 2, name: "transformers" })).toBeVisible();
      const work = screen.getByRole("region", { name: "Your work" });
      expect(work).toHaveTextContent("lasts for this visit only");
      expect(work).toHaveTextContent("1 lesson marked done");
      expect(
        within(region).getByRole("link", { name: "Continue learning: transformers" }),
      ).toBeVisible();
    } finally {
      blocked.mockRestore();
    }
  });
});

describe("Atlas: 429 wait", () => {
  it("caps a very long Retry-After at an hour", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.use(
      recordedHandler(
        {
          ...build.postRateLimited,
          headers: { ...build.postRateLimited.headers, "retry-after": "999999" },
        },
        { matchBody: false },
      ),
    );
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    renderRoute("/");
    await user.type(await screen.findByRole("searchbox", { name: "Research topic" }), "graph");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Build landscape" }),
    );
    const notice = await screen.findByRole("status", { name: "Too many requests" });
    expect(notice).toHaveTextContent(/try again in about 60 minutes/);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3600 * 1000 + 500);
    });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeEnabled();
  });
});
