import { X } from "lucide-react";
import { Failure } from "../../components/ui/Failure";
import type { LandscapeModel } from "../../data/landscapeModel";
import { themeSwatch } from "../../design/classes";
import { Eyebrow, Swatch } from "../../design/primitives";
import type { Selection, WorkspaceParams } from "./workspaceUrl";

/**
 * The rail's key: the landscape's themes (colour, rail title, paper count; each opens the theme
 * in the Inspector) and the active filters from the URL. It renders from the landscape document;
 * while that loads, or if it fails, it says so and the rest of the workspace still works.
 */
export function ThemeKey({
  model,
  status,
  onRetry,
  params,
  selection,
  onSelect,
  onClearYear,
}: {
  model: LandscapeModel | undefined;
  status: { pending: boolean; error: unknown };
  onRetry: () => void;
  params: WorkspaceParams;
  selection: Selection | null;
  onSelect: (selection: Selection) => void;
  onClearYear: () => void;
}) {
  return (
    <div className="grid content-start gap-5 text-sm">
      <section aria-labelledby="key-themes" className="grid gap-1.5">
        <Eyebrow id="key-themes">Themes</Eyebrow>
        {model === undefined ? (
          status.error !== null && !status.pending ? (
            <Failure error={status.error} onRetry={onRetry} />
          ) : (
            <p role="status" className="text-muted">
              Loading the themes…
            </p>
          )
        ) : (
          <ul className="grid gap-0.5">
            {model.themes.map((theme) => {
              const short = model.shortTitle.get(theme.id) ?? theme.title;
              const count = model.papersByTheme.get(theme.id)?.length ?? 0;
              const active = selection?.kind === "theme" && selection.rank === theme.rank;
              return (
                <li key={theme.id}>
                  <button
                    type="button"
                    aria-pressed={active}
                    title={theme.title}
                    onClick={() => {
                      onSelect({ kind: "theme", rank: theme.rank });
                    }}
                    className={`grid w-full cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2 rounded-control px-2 py-1.5 text-left text-ink ${
                      active ? "bg-nova-soft" : "hover:bg-tone-2"
                    }`}
                  >
                    <Swatch className={themeSwatch(theme.rank)} />
                    {/* The name is the visible text with spoken separators: "BM25, 5 papers". */}
                    <span className="truncate">
                      {short}
                      <span className="sr-only">, </span>
                    </span>
                    <span className="text-[12px] text-muted tabular-nums">
                      {count}
                      <span className="sr-only">{count === 1 ? " paper" : " papers"}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>
      <section aria-labelledby="key-filters" className="grid gap-1.5">
        <Eyebrow id="key-filters">Filters</Eyebrow>
        {params.year === null ? (
          <p className="text-muted">No filters are set.</p>
        ) : (
          <p>
            <button
              type="button"
              onClick={onClearYear}
              aria-label={`Year ${String(params.year)}, clear filter`}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-accent bg-accent-soft px-2.5 py-0.5 text-[13px] text-ink"
            >
              Year {params.year}
              <X size={12} aria-hidden="true" />
            </button>
          </p>
        )}
      </section>
    </div>
  );
}
