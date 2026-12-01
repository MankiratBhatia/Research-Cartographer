import { ListFilter, X } from "lucide-react";
import { useState } from "react";
import type { TopicSummary } from "../../api/types";
import { Modal } from "../../components/ui/Modal";
import { Inspector } from "./Inspector";
import { LegendContent } from "./LegendRail";
import { LENS_INFO } from "./lenses";
import { LensTabs } from "./LensTabs";
import { useWorkspaceView } from "./useWorkspaceView";
import type { Lens } from "./workspaceUrl";

/**
 * The workspace frame: header with the landscape's context, lens tabs, legend rail, lens canvas
 * and Inspector. Lenses are placeholders until C5 to C9; the frame and its URL state are final.
 */
export function WorkspaceLayout({
  slug,
  lens,
  topic,
}: {
  slug: string;
  lens: Lens;
  topic: TopicSummary;
}) {
  const view = useWorkspaceView(slug);
  const [legendOpen, setLegendOpen] = useState(false);
  const info = LENS_INFO.find((l) => l.id === lens);
  const current = view.params.version === null || view.params.version === topic.version;

  const legend = (
    <LegendContent
      params={view.params}
      onClearYear={() => {
        view.setParams({ year: null });
      }}
    />
  );

  return (
    <div className="flex flex-1 flex-col">
      <header className="grid gap-2 border-b border-line bg-surface px-4 pt-4 min-[720px]:px-5">
        <h1 className="text-2xl leading-tight font-bold min-[720px]:text-3xl">{topic.topic}</h1>
        <p className="text-[13.5px] text-muted">
          {current ? (
            <>
              Version {topic.version} · {topic.paper_count} papers
            </>
          ) : (
            <>Version {view.params.version} requested</>
          )}
        </p>
        <LensTabs current={lens} hrefFor={view.href} />
      </header>

      <div
        className={`grid flex-1 min-[720px]:grid-cols-[14rem_minmax(0,1fr)] ${
          view.selection === null ? "" : "min-[1100px]:grid-cols-[14rem_minmax(0,1fr)_22rem]"
        }`}
      >
        <aside
          aria-label="Legend"
          className="hidden border-r border-line bg-surface p-4 min-[720px]:block"
        >
          {legend}
        </aside>

        <section
          id="lens"
          aria-labelledby="lens-title"
          className="grid min-w-0 content-start gap-3 p-4 min-[720px]:p-6"
        >
          <div className="flex items-center justify-between gap-3">
            <h2 id="lens-title" className="text-xl font-semibold">
              {info?.label}
            </h2>
            <button
              type="button"
              onClick={() => {
                setLegendOpen(true);
              }}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-control border border-line bg-surface px-3 py-1.5 text-sm text-ink min-[720px]:hidden"
            >
              <ListFilter size={15} aria-hidden="true" />
              Legend
            </button>
          </div>
          <div className="grid gap-1 rounded-card border border-dashed border-line bg-sunk p-6 text-muted">
            <p className="text-ink">{info?.summary}</p>
            <p>This view is not available in this version of NOVARA yet.</p>
          </div>
        </section>

        {view.selection !== null && (
          <Inspector selection={view.selection} onClose={view.closeInspector} />
        )}
      </div>

      <Modal
        open={legendOpen}
        onClose={() => {
          setLegendOpen(false);
        }}
        label="Legend"
        placement="bottom"
      >
        <div className="grid gap-3 p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Legend</h2>
            <button
              type="button"
              onClick={() => {
                setLegendOpen(false);
              }}
              aria-label="Close legend"
              className="grid size-8 cursor-pointer place-items-center rounded-control border border-line bg-surface text-ink"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>
          {legend}
        </div>
      </Modal>
    </div>
  );
}
