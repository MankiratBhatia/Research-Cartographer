import { Link, Outlet } from "react-router";
import { Wordmark } from "../components/Logo";

/** Minimal frame for the foundation build; the real app shell arrives in C3. */
export function RootLayout() {
  return (
    <div className="min-h-dvh">
      <a
        href="#main"
        className="sr-only rounded-control bg-surface px-3 py-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl items-center px-4 py-2.5">
          <Link to="/" className="no-underline" aria-label="NOVARA home">
            <Wordmark />
          </Link>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-6xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}
