import { useQuery } from "@tanstack/react-query";
import { ListFilter, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { landscapeQuery } from "../../api/queries";
import type { TopicSummary } from "../../api/types";
import { Modal } from "../../components/ui/Modal";
import { buildLandscapeModel } from "../../data/landscapeModel";
import { Button, Eyebrow, IconButton } from "../../design/primitives";
import { rememberOpened } from "../../lib/recent";
import { useMediaQuery, WIDE } from "../../lib/useMediaQuery";
import { SignatureStrip } from "../../visuals/charts";
import { LearnLens } from "../learn/LearnLens";
import { Inspector } from "./Inspector";
import { LENS_INFO, STAGE_NAMES } from "./lenses";
import { LensRail } from "./LensRail";
import { ThemeKey } from "./ThemeKey";
import { useWorkspaceView } from "./useWorkspaceView";
import type { Lens } from "./workspaceUrl";

/**
 * The workspace frame (R5.1): a header band with the landscape's context, the rail (lenses by
 * learning stage, the theme key, the filters), the lens canvas and the Inspector. The rail is a
 * column from 720 px; below that the lenses are a row under the header and the key opens as a
 * sheet. Lenses are placeholders until their own steps (R5.2 onwards).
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
  const wide = useMediaQuery(WIDE);
  // The Atlas's "Your work" lists what this browser opened (local only).
  useEffect(() => {
    rememberOpened(slug);
  }, [slug]);
  const [keyOpen, setKeyOpen] = useState(false);
  const info = LENS_INFO.find((l) => l.id === lens);
  const current = view.params.version === null || view.params.version === topic.version;

  // The current version is asked for without `?version`, so it shares one cache entry.
  const doc = useQuery(landscapeQuery(slug, current ? null : view.params.version));
  const model = useMemo(
    () => (doc.data === undefined ? undefined : buildLandscapeModel(doc.data)),
    [doc.data],
  );

  const key = (
    <ThemeKey
      model={model}
      status={{ pending: doc.isPending, error: doc.error }}
      onRetry={() => void doc.refetch()}
      params={view.params}
      selection={view.selection}
      onSelect={(selection) => {
        setKeyOpen(false);
        view.select(selection);
      }}
      onClearYear={() => {
        view.setParams({ year: null });
      }}
    />
  );

  const years = model?.years ?? [];
  const span =
    years.length === 0
      ? null
      : `${String(years[0]?.year)}–${String(years[years.length - 1]?.year)}`;

  return (
    <div className="flex flex-1 flex-col">
      <header className="grid grid-cols-[minmax(0,1fr)] gap-1 border-b border-line bg-surface px-4 pt-4 min-[720px]:px-(--pad) min-[720px]:pb-4">
        <Eyebrow>Landscape</Eyebrow>
        <h1 className="text-2xl leading-tight font-bold min-[720px]:text-[28px]">{topic.topic}</h1>
        <p className="text-[13.5px] text-muted">
          {current ? (
            <>
              Version {topic.version} · {topic.paper_count} papers
              {model !== undefined && (
                <>
                  {" "}
                  · {model.themes.length} themes{span !== null && <> · {span}</>}
                </>
              )}
            </>
          ) : (
            <>Version {view.params.version} requested</>
          )}
        </p>
        {model !== undefined && (
          <div className="mt-1 max-w-xl">
            <SignatureStrip model={model} label="Papers by theme" />
          </div>
        )}
        {!wide && (
          <div className="mt-1">
            <LensRail current={lens} hrefFor={view.href} />
          </div>
        )}
      </header>

      <div
        className={`grid flex-1 min-[720px]:grid-cols-[15rem_minmax(0,1fr)] ${
          view.selection === null ? "" : "min-[1100px]:grid-cols-[15rem_minmax(0,1fr)_23rem]"
        }`}
      >
        {wide && (
          <aside
            aria-label="Workspace rail"
            className="grid content-start gap-6 border-r border-line bg-surface p-3"
          >
            <LensRail current={lens} hrefFor={view.href} />
            <div className="px-1">{key}</div>
          </aside>
        )}

        <section
          id="lens"
          aria-labelledby="lens-title"
          className="grid min-w-0 content-start gap-3 p-4 min-[720px]:p-6"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="grid gap-0.5">
              {info !== undefined && <Eyebrow>{STAGE_NAMES[info.stage]}</Eyebrow>}
              <h2 id="lens-title" className="text-xl font-semibold">
                {info?.label}
              </h2>
            </div>
            {!wide && (
              <Button
                size="sm"
                onClick={() => {
                  setKeyOpen(true);
                }}
              >
                <ListFilter size={15} aria-hidden="true" />
                Themes and filters
              </Button>
            )}
          </div>
          {lens === "learn" ? (
            <LearnLens
              // A new topic is a new course: its opening lesson is chosen afresh.
              key={slug}
              slug={slug}
              params={view.params}
              href={view.href}
              selection={view.selection}
              select={view.select}
            />
          ) : (
            <div className="grid gap-1 rounded-card border border-dashed border-line bg-sunk p-6 text-muted">
              <p className="text-ink">{info?.summary}</p>
              <p>This view is not available in this version of NOVARA yet.</p>
            </div>
          )}
        </section>

        {view.selection !== null && (
          <Inspector
            slug={slug}
            selection={view.selection}
            onClose={view.closeInspector}
            model={model}
            variant={wide ? "pane" : "sheet"}
          />
        )}
      </div>

      <Modal
        open={keyOpen && !wide}
        onClose={() => {
          setKeyOpen(false);
        }}
        label="Themes and filters"
        placement="bottom"
      >
        <div className="grid max-h-[75dvh] gap-3 overflow-y-auto p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Themes and filters</h2>
            <IconButton
              label="Close themes and filters"
              onClick={() => {
                setKeyOpen(false);
              }}
            >
              <X size={16} aria-hidden="true" />
            </IconButton>
          </div>
          {key}
        </div>
      </Modal>
    </div>
  );
}
