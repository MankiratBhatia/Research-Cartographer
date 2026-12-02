import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "@fontsource/space-grotesk/500.css";
import "@fontsource/space-grotesk/600.css";
import "@fontsource/space-grotesk/700.css";
import "./styles/index.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { GlobalErrorBoundary } from "./app/GlobalErrorBoundary";
import { Providers } from "./app/Providers";
import { makeQueryClient } from "./app/queryClient";
import { routes } from "./app/routes";

const container = document.getElementById("root");
if (container === null) throw new Error("index.html has no #root element");

const router = createBrowserRouter(routes);
const queryClient = makeQueryClient();

createRoot(container).render(
  <StrictMode>
    <GlobalErrorBoundary>
      <Providers client={queryClient}>
        <RouterProvider router={router} />
      </Providers>
    </GlobalErrorBoundary>
  </StrictMode>,
);
