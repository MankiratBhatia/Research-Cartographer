import type { RouteObject } from "react-router";
import { RootLayout } from "./RootLayout";
import { RouteError } from "./RouteError";
import { FoundationHome } from "./pages/FoundationHome";
import { NotFound } from "./pages/NotFound";

/** The route table, shared by the browser router and the tests' memory router. */
export const routes: RouteObject[] = [
  {
    path: "/",
    element: <RootLayout />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <FoundationHome /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];
