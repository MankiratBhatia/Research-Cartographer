import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient } from "@tanstack/react-query";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "./Providers";
import { GlobalErrorBoundary } from "./GlobalErrorBoundary";
import { renderRoute } from "../test/render";
import { RouteError } from "./RouteError";
import { AppShell } from "./AppShell";

const SECRET = "secret-token-from-an-exception <img src=x onerror=alert(1)>";

function Boom(): never {
  throw new Error(SECRET);
}

describe("route error boundary", () => {
  it("keeps the app bar and shows fixed sentences with a way home when a page throws", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const router = createMemoryRouter(
      [
        {
          path: "/",
          element: <AppShell />,
          errorElement: <RouteError />,
          children: [
            {
              errorElement: <RouteError embedded />,
              children: [
                { path: "boom", element: <Boom /> },
                { index: true, element: <p>home</p> },
              ],
            },
          ],
        },
      ],
      { initialEntries: ["/boom"] },
    );
    render(
      <Providers client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByRole("heading", { name: "Something went wrong" })).toBeVisible();
    expect(document.body.textContent).not.toContain("secret-token");
    expect(screen.getByRole("link", { name: "NOVARA home" })).toBeVisible();
    await userEvent.setup().click(screen.getByRole("link", { name: "Go to the start page" }));
    expect(await screen.findByText("home")).toBeVisible();
  });

  it("replaces the whole page when the shell itself fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const router = createMemoryRouter([
      { path: "/", element: <Boom />, errorElement: <RouteError /> },
    ]);
    render(<RouterProvider router={router} />);
    expect(await screen.findByRole("heading", { name: "Something went wrong" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Go to the start page" })).toHaveAttribute("href", "/");
    expect(document.body.textContent).not.toContain("secret-token");
  });

  it("the real route table shows the not-found page inside the shell", async () => {
    renderRoute("/l/rag/extra/segments");
    expect(await screen.findByRole("heading", { name: "This page doesn't exist" })).toBeVisible();
    expect(screen.getByRole("link", { name: "NOVARA home" })).toBeVisible();
  });
});

describe("global error boundary", () => {
  it("catches a render failure outside the router with a fixed message and a plain link", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <GlobalErrorBoundary>
        <Boom />
      </GlobalErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
    expect(document.body.textContent).not.toContain("secret-token");
    expect(screen.getByRole("link", { name: "Go to the start page" })).toHaveAttribute("href", "/");
  });

  it("renders its children when nothing fails", () => {
    render(
      <GlobalErrorBoundary>
        <p>fine</p>
      </GlobalErrorBoundary>,
    );
    expect(screen.getByText("fine")).toBeVisible();
  });
});
