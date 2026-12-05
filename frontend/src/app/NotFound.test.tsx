import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderRoute } from "../test/render";

describe("not-found page", () => {
  it("renders for unknown addresses, with a way back to the Atlas", async () => {
    const user = userEvent.setup();
    const { router } = renderRoute("/no/such/page");
    expect(await screen.findByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
    await user.click(screen.getByRole("link", { name: "Go to the start page" }));
    expect(router.state.location.pathname).toBe("/");
    expect(
      await screen.findByRole("heading", { level: 1, name: /Understand a research field/ }),
    ).toBeVisible();
  });
});
