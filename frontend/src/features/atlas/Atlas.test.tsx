import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { pageMarkup } from "../../test/dom";
import { build, recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { recordedHandler, replay, sequenceHandler, server, type Seen } from "../../test/server";
import { holdsCancelToken, joinedBuild } from "../build/buildSessions";

afterEach(() => {
  vi.useRealTimers();
});

const topics = recorded.topics.body;
/** The scratch server's world before any build: it has no landscape at all. */
const emptyWorld = () => http.get("*/api/topics", () => replay(build.topicsEmpty));
const HYPER = "hyperspectral image fusion";

/** A tripwire: any POST that reaches it fails the test. Counts what it saw. */
function postTripwire() {
  const seen: string[] = [];
  server.use(
    http.post("*/api/landscapes", () => {
      seen.push("POST");
      return new HttpResponse(null, { status: 500 });
    }),
  );
  return seen;
}

function box() {
  return screen.findByRole("searchbox", { name: "Research topic" });
}

/** The register: one row per stored landscape (its direct children). */
async function registerRows(): Promise<HTMLElement[]> {
  const list = await screen.findByRole("list", { name: "Stored landscapes" });
  return Array.from(list.children) as HTMLElement[];
}

function rowOf(rows: HTMLElement[], topic: string): HTMLElement {
  const row = rows.find((r) => within(r).queryByRole("link", { name: topic }) !== null);
  if (row === undefined) throw new Error(`no register row for ${topic}`);
  return row;
}

/** Every request that could build is confirmed first (R5.3): confirm it. */
async function confirm(user: ReturnType<typeof userEvent.setup>) {
  const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
  await user.click(within(dialog).getByRole("button", { name: "Build landscape" }));
}

describe("Atlas: stored landscapes", () => {
  it("lists every stored landscape in the register with its /api/topics fields", async () => {
    renderRoute("/");
    expect(
      await screen.findByRole("heading", { level: 1, name: /Understand a research field/ }),
    ).toBeVisible();
    const rows = await registerRows();
    expect(rows).toHaveLength(topics.length);
    const rag = topics.find((t) => t.slug === "rag");
    const row = rowOf(rows, "rag");
    expect(row).toHaveTextContent(`Version ${String(rag?.version)} · generated 23 Nov 2026`);
    expect(within(row).getByRole("link", { name: "rag" })).toHaveAttribute("href", "/l/rag");
    expect(within(row).getByText("papers").nextElementSibling).toHaveTextContent(
      String(rag?.paper_count),
    );
  });

  it("filters as you type, by topic text and by slug, ignoring case", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), "TRANSFORM");
    const rows = await registerRows();
    expect(rows).toHaveLength(1);
    expect(
      within(rowOf(rows, "transformers")).getByRole("link", { name: "transformers" }),
    ).toBeVisible();
    expect(screen.getByText("1 of 4 match")).toBeVisible();
    // While filtering, the featured plate steps aside.
    expect(screen.queryByRole("region", { name: /rag|transformers/ })).not.toBeInTheDocument();

    await user.clear(await box());
    await user.type(await box(), "hyperspectral-image");
    expect(rowOf(await registerRows(), HYPER)).toBeVisible();

    await user.clear(await box());
    await user.type(await box(), "zzz");
    expect(screen.getByText("No stored landscape matches what you typed.")).toBeVisible();
    expect(screen.queryByRole("list", { name: "Stored landscapes" })).not.toBeInTheDocument();
  });

  it("opens a stored landscape from its register row without any POST", async () => {
    const posts = postTripwire();
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.click(within(rowOf(await registerRows(), "rag")).getByRole("link", { name: "rag" }));
    expect(router.state.location.pathname).toBe("/l/rag");
    expect(posts).toEqual([]);
  });

  it("opens an exact match on Enter without any POST, whichever the case", async () => {
    const posts = postTripwire();
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), "  Hyperspectral Image Fusion {Enter}");
    expect(router.state.location.pathname).toBe("/l/hyperspectral-image-fusion");
    expect(posts).toEqual([]);
  });

  it("offers real stored topics as examples that fill the box", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    await registerRows();
    const chip = screen.getByRole("button", { name: "transformers" });
    await user.click(chip);
    expect(await box()).toHaveValue("transformers");
    expect(await box()).toHaveFocus();
    expect(screen.getByRole("button", { name: "Open landscape" })).toBeEnabled();
  });

  it("shows an empty state when nothing is stored", async () => {
    server.use(http.get("*/api/topics", () => replay(build.topicsEmpty)));
    renderRoute("/");
    expect(await screen.findByText("No landscapes are stored yet.")).toBeVisible();
    expect(screen.queryByText("Examples:")).not.toBeInTheDocument();
  });

  it("explains a failed load with a fixed sentence and a retry that recovers", async () => {
    server.use(http.get("*/api/topics", () => HttpResponse.error()));
    const user = userEvent.setup();
    renderRoute("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.resetHandlers();
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(rowOf(await registerRows(), "rag")).toBeVisible();
  });
});

describe("Atlas: mapping a topic", () => {
  it("refuses a blank topic before any request and caps the length", async () => {
    const posts = postTripwire();
    const user = userEvent.setup();
    renderRoute("/");
    const input = await box();
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();
    await user.type(input, "   {Enter}");
    expect(posts).toEqual([]);
    expect(input).toHaveAttribute("maxlength", "1000");
  });

  it("Development Mode: confirms, then shows the server's own 503 sentence with the landscapes below", async () => {
    const seen: Seen[] = [];
    server.use(recordedHandler(build.postPaused, { seen }));
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), "speculative decoding");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    expect(seen).toEqual([]);
    await confirm(user);

    const notice = await screen.findByRole("status", { name: "New builds are paused" });
    expect(within(notice).getByText(build.postPaused.body.detail)).toBeVisible();
    expect(within(notice).getByText(build.postPaused.body.title)).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(seen).toEqual([
      { body: { topic: "speculative decoding", force_refresh: false }, cancelToken: null },
    ]);
    expect(router.state.location.pathname).toBe("/");
    // The stored landscapes are still there to open.
    expect(rowOf(await registerRows(), "rag")).toBeVisible();
  });

  it("states the pause from health before any request", async () => {
    renderRoute("/");
    expect(await screen.findByText(recorded.health.body.generation.detail)).toBeVisible();
  });

  it("Development Mode: the server answers 200 for a spelling it resolves to a stored topic, and the workspace renders", async () => {
    // The recorded variant ("... fusion.") has no exact match in the normal recorded list, so
    // the question goes to the server, which is the authority; it answers 200 while paused.
    server.use(recordedHandler(build.postCachedVariant));
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), `${HYPER}.`);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    expect(
      await screen.findByRole("heading", { level: 1, name: HYPER }, { timeout: 3000 }),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe("/l/hyperspectral-image-fusion");
    expect(screen.queryByText("No stored landscape matches this address")).not.toBeInTheDocument();
  });

  it("refreshes the stored landscapes before opening a 200, so a landscape the list lacked is found", async () => {
    // The page's list is the scratch server's before-the-build world; by the time the server
    // answers 200 its list has the landscape. The workspace must find it, not show not-found.
    let lists = 0;
    server.use(
      http.get("*/api/topics", () =>
        replay(lists++ < 2 ? build.topicsEmpty : build.topicsAfterBuild),
      ),
      recordedHandler(build.postCached),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    expect(await screen.findByRole("heading", { level: 1, name: HYPER })).toBeVisible();
  });

  it("waits for the stored list before deciding, so an exact name never sends a POST", async () => {
    const posts = postTripwire();
    server.use(
      http.get("*/api/topics", async () => {
        await delay(150);
        return replay(recorded.topics);
      }),
    );
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), "rag{Enter}");
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/l/rag");
    });
    expect(posts).toEqual([]);
  });

  it("asks the server when the stored list cannot be loaded", async () => {
    const seen: Seen[] = [];
    server.use(
      http.get("*/api/topics", () => HttpResponse.error()),
      recordedHandler(build.postPaused, { seen }),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), "speculative decoding{Enter}");
    await confirm(user);
    expect(await screen.findByRole("status", { name: "New builds are paused" })).toBeVisible();
    expect(seen).toHaveLength(1);
  });

  it("reads health afresh at submit: a page that loaded while paused describes builds as available once they are", async () => {
    let reads = 0;
    server.use(
      http.get("*/api/health", () =>
        replay(reads++ === 0 ? recorded.health : build.healthGenerationRunning),
      ),
      emptyWorld(),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await screen.findByText(recorded.health.body.generation.detail);
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
    expect(dialog).not.toHaveTextContent(recorded.health.body.generation.detail);
    expect(dialog).not.toHaveTextContent(/the server refuses/);
  });

  it("confirms even while paused, quoting the pause, and sends nothing on Cancel", async () => {
    const posts = postTripwire();
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), "speculative decoding");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
    expect(dialog).toHaveTextContent(recorded.health.body.generation.detail);
    expect(dialog).toHaveTextContent(/the server refuses and nothing is built/);
    expect(dialog.textContent).not.toMatch(/[₹$€]|\d/);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts).toEqual([]);
  });

  it("asks for confirmation when builds are available, and sends nothing on Cancel", async () => {
    const posts = postTripwire();
    server.use(
      http.get("*/api/health", () => replay(build.healthGenerationRunning)),
      emptyWorld(),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));

    const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
    expect(within(dialog).getByText(HYPER)).toBeVisible();
    // The recorded health says replies come from fixtures, and the dialog says so.
    expect(dialog).toHaveTextContent(/saved replies instead of calling a language model/);
    // No invented cost or time.
    expect(dialog.textContent).not.toMatch(/[₹$€]|\d/);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts).toEqual([]);
  });

  it("describes a paid pipeline when the server's replies are live", async () => {
    server.use(
      http.get("*/api/health", () => replay(recorded.healthAvailable)),
      emptyWorld(),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/paid pipeline/);
    expect(dialog).toHaveTextContent(/operator limits what one build may cost/);
    expect(dialog.textContent).not.toMatch(/[₹$€]|\d/);
  });

  it("does not repeat an older health answer when the fresh read fails", async () => {
    let reads = 0;
    server.use(
      http.get("*/api/health", () =>
        reads++ === 0 ? replay(recorded.health) : HttpResponse.error(),
      ),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await screen.findByText(recorded.health.body.generation.detail);
    await user.type(await box(), "speculative decoding");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
    expect(dialog).not.toHaveTextContent(/the server refuses/);
  });

  it("asks when health cannot be read, since a request might then start a build", async () => {
    server.use(
      http.get("*/api/health", () => HttpResponse.error()),
      emptyWorld(),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    expect(await screen.findByRole("dialog", { name: "Build a new landscape" })).toBeVisible();
  });

  it("Generation Mode: a confirmed request that starts a build moves to the Build page and keeps the token in memory", async () => {
    const seen: Seen[] = [];
    const job = build.postCreated.body;
    server.use(
      http.get("*/api/health", () => replay(build.healthGenerationRunning)),
      emptyWorld(),
      recordedHandler(build.postCreated, { seen }),
      sequenceHandler(`/api/jobs/${job.job_id}`, [build.jobQueued]).handler,
    );
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Build landscape" }),
    );

    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe(`/build/${job.job_id}`);
    });
    expect(seen).toHaveLength(1);
    expect(holdsCancelToken(job.job_id)).toBe(true);
    expect(joinedBuild(job.job_id)).toBe(false);
    // Not in the address, the page or any store.
    expect(router.state.location.search + router.state.location.hash).toBe("");
    expect(JSON.stringify(router.state.location.state)).not.toContain(job.cancel_token ?? "x");
    expect(pageMarkup()).not.toContain(job.cancel_token ?? "x");
    expect(JSON.stringify(Object.entries(localStorage))).not.toContain(job.cancel_token ?? "x");
    expect(JSON.stringify(Object.entries(sessionStorage))).not.toContain(job.cancel_token ?? "x");
  });

  it("Generation Mode: a request that joins a running build has no token", async () => {
    const job = build.postJoined.body;
    server.use(
      http.get("*/api/health", () => replay(build.healthGenerationRunning)),
      emptyWorld(),
      recordedHandler(build.postJoined),
      sequenceHandler(`/api/jobs/${job.job_id}`, [build.jobRunningSearch]).handler,
    );
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Build landscape" }),
    );
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe(`/build/${job.job_id}`);
    });
    expect(holdsCancelToken(job.job_id)).toBe(false);
    expect(joinedBuild(job.job_id)).toBe(true);
    expect(await screen.findByText(/Only the request that started it can cancel it/)).toBeVisible();
  });

  it("shows the server's sentence for a topic it refuses (422)", async () => {
    // The recorded refusal is for a blank topic, which the client never sends; the sentence is
    // the API's own, so answer a topic the client does allow with it.
    server.use(recordedHandler(build.postInvalidTopic, { matchBody: false }));
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), "x y");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(build.postInvalidTopic.body.detail);
  });

  it("429: shows the sentence, disables the action for the Retry-After interval, then allows it again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const wait = Number(build.postRateLimited.headers["retry-after"]);
    expect(wait).toBeGreaterThan(60);
    server.use(recordedHandler(build.postRateLimited));
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    renderRoute("/");
    await user.type(await box(), "graph neural networks");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);

    const notice = await screen.findByRole("status", { name: "Too many requests" });
    expect(notice).toHaveTextContent(build.postRateLimited.body.detail);
    expect(notice).toHaveTextContent(/try again in about 59 minutes/);
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync((wait - 1) * 1000);
    });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeEnabled();
    expect(screen.queryByRole("status", { name: "Too many requests" })).not.toBeInTheDocument();
  });

  it("shows a fixed sentence when the API cannot be reached, and retries", async () => {
    server.use(http.post("*/api/landscapes", () => HttpResponse.error()));
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), "speculative decoding");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.use(recordedHandler(build.postPaused));
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    await confirm(user);
    expect(await screen.findByRole("status", { name: "New builds are paused" })).toBeVisible();
  });

  it("a retry after a failure goes through the same confirmation as Submit", async () => {
    server.use(
      http.get("*/api/health", () => replay(build.healthGenerationRunning)),
      emptyWorld(),
      http.post("*/api/landscapes", () => HttpResponse.error()),
    );
    const user = userEvent.setup();
    renderRoute("/");
    await user.type(await box(), HYPER);
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Build landscape" }),
    );
    const alert = await screen.findByRole("alert");
    // The retry must not POST again until the person has confirmed again.
    let posts = 0;
    server.use(
      http.post("*/api/landscapes", () => {
        posts += 1;
        return replay(build.postPaused);
      }),
    );
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    const dialog = await screen.findByRole("dialog", { name: "Build a new landscape" });
    expect(posts).toBe(0);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(posts).toBe(0);
  });

  it("keeps the 429 wait when the person opens a landscape and comes back", async () => {
    server.use(recordedHandler(build.postRateLimited));
    const user = userEvent.setup();
    const first = renderRoute("/");
    await user.type(await box(), "graph neural networks");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    await screen.findByRole("status", { name: "Too many requests" });
    first.unmount();

    renderRoute("/");
    expect(await screen.findByRole("status", { name: "Too many requests" })).toHaveTextContent(
      build.postRateLimited.body.detail,
    );
    await user.type(await box(), "anything");
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();
  });

  it("429 without a readable Retry-After keeps the action off for 60 seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // The recorded 429 with its header left out: the case the client must still handle.
    server.use(recordedHandler({ ...build.postRateLimited, headers: {} }));
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    renderRoute("/");
    await user.type(await box(), "graph neural networks");
    await user.click(screen.getByRole("button", { name: "Map this topic" }));
    await confirm(user);
    await screen.findByRole("status", { name: "Too many requests" });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(59_000);
    });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeDisabled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(screen.getByRole("button", { name: "Map this topic" })).toBeEnabled();
  });

  it("prefills the box from ?topic= without submitting, and ignores an over-long value", async () => {
    const posts = postTripwire();
    renderRoute(`/?topic=${encodeURIComponent("origami folding robotics")}`);
    expect(await box()).toHaveValue("origami folding robotics");
    expect(posts).toEqual([]);
  });

  it("ignores an over-long ?topic=", async () => {
    renderRoute(`/?topic=${"a".repeat(1001)}`);
    expect(await box()).toHaveValue("");
  });
});

describe("Atlas: keyboard", () => {
  it("reaches the box, the examples and the cards by Tab, and submits with Enter", async () => {
    const user = userEvent.setup();
    renderRoute("/");
    await screen.findByRole("list");
    await user.click(document.body);
    await user.tab(); // skip link
    await user.tab(); // wordmark
    for (let i = 0; i < 10 && document.activeElement !== (await box()); i++) await user.tab();
    expect(await box()).toHaveFocus();
    await user.tab(); // submit, disabled while empty, so the first example comes next
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: topics[0]?.topic ?? "" }),
    );
  });
});
