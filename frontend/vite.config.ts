/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";
import { applyCsp, buildCsp } from "./scripts/csp.ts";
import { parseApiBaseUrl } from "./src/lib/apiBase.ts";

const root = fileURLToPath(new URL(".", import.meta.url));

function contentSecurityPolicy(apiOrigin: string): Plugin {
  let isBuild = false;
  return {
    name: "novara-csp",
    configResolved(config) {
      isBuild = config.command === "build";
    },
    transformIndexHtml(html) {
      return applyCsp(html, isBuild ? buildCsp(apiOrigin) : null);
    },
  };
}

export default defineConfig(({ mode }) => {
  // Only VITE_ variables are loaded for the app; an invalid API origin fails the build.
  const env = loadEnv(mode, root, "VITE_");
  const apiOrigin = parseApiBaseUrl(env.VITE_API_BASE_URL);
  // Read by Vite in Node only (never bundled): where `npm run dev` forwards /api.
  const proxyTarget = process.env.NOVARA_API_PROXY ?? "http://127.0.0.1:8000";

  return {
    root,
    envDir: root,
    envPrefix: "VITE_",
    plugins: [react(), tailwindcss(), contentSecurityPolicy(apiOrigin)],
    build: {
      // Nothing inlined as data: URIs, so the CSP needs no `data:` source.
      assetsInlineLimit: 0,
      sourcemap: false,
    },
    server: {
      port: 5173,
      strictPort: true,
      proxy: { "/api": { target: proxyTarget, changeOrigin: false } },
    },
    preview: {
      port: 4173,
      strictPort: true,
      headers: {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}", "scripts/**/*.test.ts"],
      restoreMocks: true,
    },
  };
});
