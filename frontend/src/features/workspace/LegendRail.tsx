import { X } from "lucide-react";
import type { WorkspaceParams } from "./workspaceUrl";

/**
 * The legend rail's content. In C3 it is a frame: the theme legend arrives with the landscape
 * document (C5); the active filters from the URL are already shown and clearable.
 */
export function LegendContent({
  params,
  onClearYear,
}: {
  params: WorkspaceParams;
  onClearYear: () => void;
}) {
  return (
    <div className="grid content-start gap-4 text-sm">
      <section aria-labelledby="legend-themes" className="grid gap-1.5">
        <h2
          id="legend-themes"
          className="font-display text-[11px] font-semibold tracking-[0.1em] text-muted uppercase"
        >
          Theme legend
        </h2>
        <p className="text-muted">The theme legend appears here when the landscape is shown.</p>
      </section>
      <section aria-labelledby="legend-filters" className="grid gap-1.5">
        <h2
          id="legend-filters"
          className="font-display text-[11px] font-semibold tracking-[0.1em] text-muted uppercase"
        >
          Filters
        </h2>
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
