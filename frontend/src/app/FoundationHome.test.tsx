import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { recorded } from "../test/fixtures";
import { renderRoute } from "../test/render";
import { server } from "../test/server";

describe("foundation start page", () => {
  it("shows the recorded Development Mode health and stored landscapes", async () => {
    renderRoute("/");
    const api = await screen.findByRole("region", { name: "API" });
    expect(await within(api).findByText(recorded.health.body.generation.title)).toBeVisible();
    expect(within(api).getByText(recorded.health.body.generation.detail)).toBeVisible();
    // Builds are paused, so the live provider is shown as unused, never as plain "Live".
    expect(within(api).getByText("Live provider (unused while paused)")).toBeVisible();

    const stored = screen.getByRole("region", { name: "Stored landscapes" });
    for (const topic of recorded.topics.body) {
      expect(await within(stored).findByText(topic.topic)).toBeVisible();
    }
  });

  it("explains an unreachable API with a fixed sentence and a retry", async () => {
    server.use(http.get("*/api/health", () => HttpResponse.error()));
    renderRoute("/");
    const alert = await within(screen.getByRole("region", { name: "API" })).findByRole("alert");
    expect(alert).toHaveTextContent("could not reach the API");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("shows the empty state when no landscape is stored", async () => {
    server.use(http.get("*/api/topics", () => HttpResponse.json([])));
    renderRoute("/");
    expect(await screen.findByText("No landscapes are stored yet.")).toBeVisible();
  });

  it("renders a not-found page for unknown addresses", async () => {
    renderRoute("/no/such/page");
    expect(await screen.findByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
  });
});
