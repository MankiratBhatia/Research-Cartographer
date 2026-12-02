import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, Outlet, useMatch } from "react-router";
import { topicsQuery } from "../api/queries";
import { Wordmark } from "../components/Logo";
import { GenerationBadge } from "../features/status/GenerationBadge";
import { isValidSlug } from "../features/workspace/workspaceUrl";
import { CommandPalette } from "./CommandPalette";
import { ThemeSwitch } from "./ThemeSwitch";

/** The landscape named in the app bar, when the address is a workspace. */
function WorkspaceCrumb() {
  const match = useMatch("/l/:slug/:lens?");
  const slug = match?.params.slug;
  const topics = useQuery(topicsQuery());
  const topic = isValidSlug(slug) ? topics.data?.find((t) => t.slug === slug) : undefined;
  if (topic === undefined) return null;
  return (
    <>
      <span aria-hidden="true" className="text-faint">
        /
      </span>
      <span className="min-w-0 truncate font-display font-semibold">{topic.topic}</span>
    </>
  );
}

/** The frame around every page: skip link, app bar, the page, the command palette. */
export function AppShell() {
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only rounded-control bg-surface px-3 py-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-30 flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-surface px-4 py-2.5">
        <Link to="/" className="flex-none no-underline" aria-label="NOVARA home">
          <Wordmark />
        </Link>
        <WorkspaceCrumb />
        <span className="flex-1" />
        <button
          type="button"
          onClick={() => {
            setPaletteOpen(true);
          }}
          aria-keyshortcuts="Control+K Meta+K"
          className="inline-flex cursor-pointer items-center gap-2 rounded-control border border-line bg-surface px-2.5 py-1.5 text-[13px] text-ink"
        >
          <Search size={14} aria-hidden="true" />
          <span>Jump to</span>
          <kbd className="hidden rounded border border-line px-1 font-mono text-[11px] text-muted min-[720px]:inline">
            Ctrl K
          </kbd>
        </button>
        <GenerationBadge />
        <ThemeSwitch />
      </header>
      <main id="main" className="flex flex-1 flex-col">
        <Outlet />
      </main>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}
