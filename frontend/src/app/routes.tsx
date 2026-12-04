import type { RouteObject } from "react-router";
import { Atlas } from "../features/atlas/Atlas";
import { BuildPage } from "../features/build/BuildPage";
import { StatusPage } from "../features/status/StatusPage";
import { Workspace } from "../features/workspace/Workspace";
import { AppShell } from "./AppShell";
import { RouteError } from "./RouteError";
import { NotFound } from "./pages/NotFound";

/**
 * The route table, shared by the browser router and the tests' memory router.
 *
 * `/` is the Atlas and `/build/:jobId` follows a build. `/l/:slug/:lens?` is the workspace; the lens and the `v`, `paper`, `concept`, `theme` and
 * `year` parameters are validated in features/workspace/workspaceUrl.ts. The inner pathless
 * route keeps the app bar on screen when a page fails; the root boundary is the last resort.
 */
export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      {
        errorElement: <RouteError embedded />,
        children: [
          { index: true, element: <Atlas /> },
          { path: "build/:jobId", element: <BuildPage /> },
          { path: "status", element: <StatusPage /> },
          { path: "l/:slug/:lens?", element: <Workspace /> },
          { path: "*", element: <NotFound /> },
        ],
      },
    ],
  },
];
