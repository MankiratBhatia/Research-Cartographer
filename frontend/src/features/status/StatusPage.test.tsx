import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { recorded } from "../../test/fixtures";
import { renderRoute } from "../../test/render";
import { replay, server } from "../../test/server";

describe("status page", () => {
  it("explains the recorded Development Mode health in plain words", async () => {
    renderRoute("/status");
    const health = await screen.findByRole("region", { name: "Service health" });
    const g = recorded.health.body.generation;
    expect(
      within(health).getByText(/Reachable\. Version 0\.1\.0, local environment\./),
    ).toBeVisible();
    expect(within(health).getByText(/at the schema this version of the API expects/)).toBeVisible();
    expect(within(health).getByText(/embedding model's files are cached/)).toBeVisible();
    expect(within(health).getByText(/Not run by this API process/)).toBeVisible();
    // The API's own fixed sentences are shown as supplied.
    expect(within(health).getByText(g.title)).toBeVisible();
    expect(within(health).getByText(g.detail)).toBeVisible();
    expect(within(health).getByText("Builds paused")).toBeVisible();
    expect(within(health).getByText(g.reason)).toBeVisible();
    expect(
      within(health).getByText(/Live provider\. A new build would send requests/),
    ).toBeVisible();
    expect(screen.getByRole("heading", { name: "About paused builds" })).toBeVisible();
    expect(screen.getByText(/as in Development Mode/)).toBeVisible();
    expect(screen.getByText(/Nothing you do on this site starts a build/)).toBeVisible();
  });

  it("says builds are available, without a reason", async () => {
    server.use(http.get("*/api/health", () => replay(recorded.healthAvailable)));
    renderRoute("/status");
    const health = await screen.findByRole("region", { name: "Service health" });
    expect(within(health).getByText("Builds available")).toBeVisible();
    expect(
      within(health).getByText(/A request for a topic with no stored landscape starts a build/),
    ).toBeVisible();
    expect(within(health).queryByText(/would be queued/)).not.toBeInTheDocument();
    expect(within(health).queryByText(/Reason code/)).not.toBeInTheDocument();
    // The paused-builds explanation is only for states where builds are not available.
    expect(screen.queryByRole("heading", { name: "About paused builds" })).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Nothing you do on this site starts a build/),
    ).not.toBeInTheDocument();
  });

  it("says the worker is unavailable", async () => {
    server.use(http.get("*/api/health", () => replay(recorded.healthWorkerStopped)));
    renderRoute("/status");
    const health = await screen.findByRole("region", { name: "Service health" });
    expect(within(health).getByText("Worker unavailable")).toBeVisible();
    const g = recorded.healthWorkerStopped.body.generation;
    expect(within(health).getByText(g.title)).toBeVisible();
    expect(within(health).getByText(g.detail)).toBeVisible();
    expect(
      within(health).getByText(/Stopped\. Builds that were accepted will not run/),
    ).toBeVisible();
    expect(screen.getByRole("heading", { name: "About paused builds" })).toBeVisible();
  });

  it("states fixtures as the source of build replies", async () => {
    server.use(http.get("*/api/health", () => replay(recorded.healthLlmFixtures)));
    renderRoute("/status");
    expect(
      await screen.findByText(/Recorded fixtures\. A new build would replay saved replies/),
    ).toBeVisible();
  });

  it("shows a fixed failure with a retry that recovers", async () => {
    server.use(http.get("*/api/health", () => HttpResponse.error()));
    renderRoute("/status");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    server.resetHandlers();
    await userEvent.setup().click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("region", { name: "Service health" })).toBeVisible();
  });

  it("is reachable from the badge", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/");
    await user.click(await screen.findByRole("link", { name: "Builds paused" }));
    expect(router.state.location.pathname).toBe("/status");
    expect(await screen.findByRole("heading", { level: 1, name: "Status" })).toBeVisible();
  });
});
