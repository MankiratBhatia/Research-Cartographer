import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { pageMarkup } from "../../test/dom";
import { build, jobOf, type Recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { recordedHandler, replay, sequenceHandler, server, type Seen } from "../../test/server";
import { forgetAllBuilds, rememberBuild } from "./buildSessions";
import { CEILING_MS } from "./jobStatus";

afterEach(() => {
  vi.useRealTimers();
  forgetAllBuilds();
});

const JOB = build.jobQueued.body.job_id;
const SECOND = build.jobSecondQueued.body.job_id;
const FAILING = build.jobFailingQueued.body.job_id;
const SECOND_TOKEN = build.postCreatedSecond.body.cancel_token ?? "";

function mount(jobId: string, steps: Recorded[]) {
  const sequence = sequenceHandler(`/api/jobs/${jobId}`, steps);
  server.use(sequence.handler);
  return { sequence, ...renderRoute(`/build/${jobId}`) };
}

/** Advances fake time by `ms` and lets the resulting requests and renders settle. */
async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function fakeTimers() {
  vi.useFakeTimers({ shouldAdvanceTime: true });
}

describe("Build page: polling", () => {
  it("follows a build from queued through each stage to complete, then opens the landscape", async () => {
    fakeTimers();
    const { sequence, router } = mount(JOB, [
      build.jobQueued,
      build.jobRunningSearch,
      build.jobRunningExtract,
      build.jobRunningGraph,
      build.jobRunningMap,
      build.jobComplete,
    ]);
    expect(
      await screen.findByRole("heading", { level: 1, name: "hyperspectral image fusion" }),
    ).toBeVisible();
    expect(screen.getByText("Waiting to start")).toBeVisible();
    expect(screen.queryByRole("listitem", { current: "step" })).not.toBeInTheDocument();

    await tick(2000);
    expect(await screen.findByRole("listitem", { current: "step" })).toHaveTextContent(
      "Search arXiv",
    );
    await tick(2000);
    const extract = await screen.findByText("Read papers");
    expect(extract.closest("li")).toHaveAttribute("aria-current", "step");
    // Counts the API reported, labelled; the count that is not yet there is absent.
    expect(screen.getByText("Papers found").nextSibling).toHaveTextContent("52");
    expect(screen.getByText("Papers chosen to read").nextSibling).toHaveTextContent("40");
    expect(screen.getByText("Papers read").nextSibling).toHaveTextContent(
      String(jobOf(build.jobRunningExtract).stage_detail.papers_done),
    );
    await tick(2000);
    expect((await screen.findByText("Link concepts")).closest("li")).toHaveAttribute(
      "aria-current",
      "step",
    );
    await tick(2000);
    expect((await screen.findByText("Draw the landscape")).closest("li")).toHaveAttribute(
      "aria-current",
      "step",
    );
    expect(
      screen.getByRole("progressbar", { name: "Draw the landscape progress" }),
    ).toHaveAttribute("value", String(Math.round(jobOf(build.jobRunningMap).progress * 100)));
    expect(sequence.count()).toBe(5);

    await tick(2000);
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe("/l/hyperspectral-image-fusion");
    });
    expect(sequence.count()).toBe(6);
    // Replaced, so Back does not return to a finished build.
    expect(router.state.historyAction).toBe("REPLACE");
  });

  it("stops polling when the build fails, and shows the API's own title and sentence", async () => {
    fakeTimers();
    const { sequence } = mount(FAILING, [
      build.jobFailingQueued,
      build.jobFailingRunningSearch,
      build.jobFailingFailed,
    ]);
    await screen.findByText("Waiting to start");
    await tick(2000);
    await tick(2000);
    const alert = await screen.findByRole("alert");
    const error = build.jobFailingFailed.body.error;
    expect(error).not.toBeNull();
    expect(within(alert).getByRole("heading", { name: error?.title ?? "" })).toBeVisible();
    expect(within(alert).getByText(error?.detail ?? "")).toBeVisible();
    expect(screen.getByText("Stopped with an error")).toBeVisible();
    const seen = sequence.count();
    expect(seen).toBe(3);
    await tick(120_000);
    expect(sequence.count()).toBe(seen);
  });

  it("stops polling when the build was cancelled", async () => {
    fakeTimers();
    const { sequence } = mount(SECOND, [build.jobSecondQueued, build.jobCancelled]);
    await screen.findByText("Waiting to start");
    await tick(2000);
    expect(await screen.findByRole("heading", { name: "This build was cancelled" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Cancel build" })).not.toBeInTheDocument();
    await tick(120_000);
    expect(sequence.count()).toBe(2);
  });

  it("waits for the response's Retry-After, and 2 seconds when it has none", async () => {
    fakeTimers();
    const slow = { ...build.jobQueued, headers: { "retry-after": "5" } };
    const first = mount(JOB, [slow]);
    await screen.findByText("Waiting to start");
    await tick(4900);
    expect(first.sequence.count()).toBe(1);
    await tick(200);
    expect(first.sequence.count()).toBe(2);
  });

  it("uses 2 seconds when no Retry-After came", async () => {
    fakeTimers();
    const bare = { ...build.jobQueued, headers: {} };
    const { sequence } = mount(JOB, [bare]);
    await screen.findByText("Waiting to start");
    await tick(1900);
    expect(sequence.count()).toBe(1);
    await tick(200);
    expect(sequence.count()).toBe(2);
  });

  it("stops at the ten minute ceiling, says so, and starts again on request", async () => {
    fakeTimers();
    const { sequence } = mount(JOB, [build.jobRunningExtract]);
    await screen.findByText("Read papers");
    // Real time also advances fake time here, so keep a margin before the ceiling.
    await tick(CEILING_MS - 30_000);
    expect(screen.queryByText(/still running/)).not.toBeInTheDocument();
    await tick(30_000);
    const notice = await screen.findByRole("status", { name: "Still running" });
    expect(notice).toHaveTextContent("still running");
    expect(notice).toHaveTextContent("stopped checking automatically after 10 minutes");
    const frozen = sequence.count();
    await tick(120_000);
    expect(sequence.count()).toBe(frozen);

    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    await user.click(within(notice).getByRole("button", { name: "Check again" }));
    await vi.waitFor(() => {
      expect(sequence.count()).toBe(frozen + 1);
    });
    expect(screen.queryByRole("status", { name: "Still running" })).not.toBeInTheDocument();
    await tick(2100);
    expect(sequence.count()).toBe(frozen + 2);
    // A new ceiling starts from here.
    await tick(CEILING_MS);
    expect(await screen.findByRole("status", { name: "Still running" })).toBeVisible();
  }, 30_000);

  it("keeps trying after a failed poll and says the last check failed", async () => {
    fakeTimers();
    let served = 0;
    server.use(
      http.get(`*/api/jobs/${JOB}`, () => {
        served += 1;
        return served === 1 ? replay(build.jobQueued) : HttpResponse.error();
      }),
    );
    renderRoute(`/build/${JOB}`);
    await screen.findByText("Waiting to start");
    await tick(2000);
    expect(await screen.findByText(/The last check failed/)).toBeVisible();
    // The last known state stays on screen.
    expect(screen.getByText("Waiting to start")).toBeVisible();
    await tick(5000);
    expect(served).toBeGreaterThan(2);
  });
});

describe("Build page: after a stop", () => {
  it("offers Try again on a failed build: the Atlas with the topic filled in, never a POST", async () => {
    server.use(http.post("*/api/landscapes", () => new HttpResponse(null, { status: 500 })));
    const user = userEvent.setup();
    const { router } = mount(FAILING, [build.jobFailingFailed]);
    await user.click(await screen.findByRole("link", { name: "Try again" }));
    expect(router.state.location.pathname).toBe("/");
    expect(new URLSearchParams(router.state.location.search).get("topic")).toBe(
      build.jobFailingFailed.body.topic,
    );
    expect(await screen.findByRole("searchbox", { name: "Research topic" })).toHaveValue(
      build.jobFailingFailed.body.topic,
    );
  });

  it("offers Try again on a cancelled build", async () => {
    mount(SECOND, [build.jobCancelled]);
    expect(await screen.findByRole("link", { name: "Try again" })).toHaveAttribute(
      "href",
      `/?topic=${encodeURIComponent(build.jobCancelled.body.topic)}`,
    );
  });

  it("says polling stopped after a refusal, instead of promising to keep trying, and can check again", async () => {
    fakeTimers();
    let served = 0;
    server.use(
      http.get(`*/api/jobs/${JOB}`, () => {
        served += 1;
        return served === 1 ? replay(build.jobQueued) : replay(build.jobNotFound);
      }),
    );
    renderRoute(`/build/${JOB}`);
    await screen.findByText("Waiting to start");
    await tick(2000);
    const notice = await screen.findByRole("status", { name: "Checking stopped" });
    expect(screen.queryByText(/will keep trying/)).not.toBeInTheDocument();
    const seen = served;
    await tick(30_000);
    expect(served).toBe(seen);
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    await user.click(within(notice).getByRole("button", { name: "Check again" }));
    await vi.waitFor(() => {
      expect(served).toBe(seen + 1);
    });
  });
});

describe("Build page: addresses", () => {
  it("never requests a job id that is not a UUID", async () => {
    renderRoute("/build/not-a-job-id");
    expect(
      await screen.findByRole("heading", { name: "This build address is not valid" }),
    ).toBeVisible();
  });

  it("shows a fixed not-found page for an id the API does not know", async () => {
    server.use(recordedHandler(build.jobNotFound));
    renderRoute("/build/00000000-0000-4000-8000-000000000000");
    expect(
      await screen.findByRole("heading", { name: "No build matches this address" }),
    ).toBeVisible();
    expect(screen.queryByText(build.jobNotFound.body.detail)).not.toBeInTheDocument();
  });

  it("explains an unreachable API and recovers on retry", async () => {
    server.use(http.get(`*/api/jobs/${JOB}`, () => HttpResponse.error()));
    const user = userEvent.setup();
    renderRoute(`/build/${JOB}`);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.resetHandlers();
    server.use(sequenceHandler(`/api/jobs/${JOB}`, [build.jobQueued]).handler);
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Waiting to start")).toBeVisible();
  });
});

describe("Build page: cancelling", () => {
  it("sends the token it holds, then shows the cancelled build; the token is never rendered or stored", async () => {
    expect(SECOND_TOKEN).not.toBe("");
    rememberBuild(SECOND, { cancelToken: SECOND_TOKEN, joined: false });
    const seen: Seen[] = [];
    server.use(recordedHandler(build.cancelAccepted, { seen }));
    mount(SECOND, [build.jobSecondQueued, build.jobCancelled]);
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Cancel build" });
    expect(pageMarkup()).not.toContain(SECOND_TOKEN);
    await user.click(button);

    expect(await screen.findByRole("heading", { name: "This build was cancelled" })).toBeVisible();
    expect(seen).toEqual([{ body: undefined, cancelToken: SECOND_TOKEN }]);
    expect(pageMarkup()).not.toContain(SECOND_TOKEN);
    expect(document.title).not.toContain(SECOND_TOKEN);
    expect(JSON.stringify(Object.entries(localStorage))).not.toContain(SECOND_TOKEN);
    expect(JSON.stringify(Object.entries(sessionStorage))).not.toContain(SECOND_TOKEN);
    expect(window.location.href).not.toContain(SECOND_TOKEN);
    // The build is over, so the tab forgets the token.
    expect(screen.queryByRole("button", { name: "Cancel build" })).not.toBeInTheDocument();
  });

  it("shows the API's sentence when the token is refused (403)", async () => {
    rememberBuild(SECOND, { cancelToken: "not-the-token", joined: false });
    server.use(recordedHandler(build.cancelForbidden));
    mount(SECOND, [build.jobSecondQueued]);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Cancel build" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(build.cancelForbidden.body.detail);
    expect(screen.getByRole("button", { name: "Cancel build" })).toBeEnabled();
  });

  it("shows the API's sentence when the build has already finished (409)", async () => {
    rememberBuild(JOB, { cancelToken: "some-token", joined: false });
    server.use(recordedHandler(build.cancelFinished));
    mount(JOB, [build.jobQueued]);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Cancel build" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(build.cancelFinished.body.detail);
  });

  it("offers no Cancel button without the token, and says who can cancel", async () => {
    mount(JOB, [build.jobQueued]);
    expect(await screen.findByText("Waiting to start")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Cancel build" })).not.toBeInTheDocument();
    expect(
      screen.getByText("Cancelling is only possible from the tab that started the build."),
    ).toBeVisible();
  });

  it("says a joined build can only be cancelled by the request that started it", async () => {
    rememberBuild(JOB, { cancelToken: null, joined: true });
    mount(JOB, [build.jobRunningSearch]);
    expect(await screen.findByText(/already running when you asked for this topic/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Cancel build" })).not.toBeInTheDocument();
  });

  it("hides Cancel once the build is over, even with a token", async () => {
    rememberBuild(FAILING, { cancelToken: "some-token", joined: false });
    mount(FAILING, [build.jobFailingFailed]);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Cancel build" })).not.toBeInTheDocument();
  });
});
