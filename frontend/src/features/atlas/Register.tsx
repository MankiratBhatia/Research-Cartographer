import { Info } from "lucide-react";
import { Link } from "react-router";
import type { TopicSummary } from "../../api/types";
import {
  ATLAS_SORTS,
  builtByRule,
  SORT_LABELS,
  usableCount,
  yearSpan,
  type AtlasSort,
} from "../../data/atlasModel";
import { themeSwatch } from "../../design/classes";
import { Swatch } from "../../design/primitives";
import { SignatureStrip } from "../../visuals/charts";
import { DEFAULT_LENS, EMPTY_PARAMS, workspaceHref } from "../workspace/workspaceUrl";
import { LandscapeActions } from "./LandscapeActions";
import { Readout, VersionLine } from "./Readout";
import type { AtlasDoc } from "./useAtlasModels";

/** Below this many papers a landscape is flagged as small (R3: the 6-paper landscape). */
const SMALL = 10;
const THEMES_SHOWN = 4;

const plural = (n: number, one: string, many = `${one}s`) => `${String(n)} ${n === 1 ? one : many}`;

/** The sort switch: links, so the order is part of the address and survives a reload. */
export function SortSwitch({
  sort,
  hrefFor,
}: {
  sort: AtlasSort;
  hrefFor: (sort: AtlasSort) => string;
}) {
  return (
    <nav aria-label="Sort the landscapes" className="flex flex-wrap items-center gap-2 text-[13px]">
      <span className="text-muted">Sort</span>
      <span className="inline-flex rounded-control border border-line bg-surface p-0.5">
        {ATLAS_SORTS.map((key) => (
          <Link
            key={key}
            to={hrefFor(key)}
            replace
            preventScrollReset
            aria-current={key === sort ? "true" : undefined}
            className="rounded-[5px] px-2.5 py-1 text-ink no-underline hover:bg-tone-2 aria-[current]:bg-accent-soft aria-[current]:font-medium"
          >
            {SORT_LABELS[key]}
          </Link>
        ))}
      </span>
    </nav>
  );
}

/** One stored landscape in the register. Its name is the main link; the actions follow. */
export function RegisterRow({
  topic,
  doc,
  lessonsDone,
}: {
  topic: TopicSummary;
  doc: AtlasDoc | undefined;
  lessonsDone: number;
}) {
  const model = doc?.model;
  const span = model === undefined ? null : yearSpan(model);
  const themes = model?.themes ?? [];
  return (
    <li className="grid grid-cols-[minmax(0,1fr)] gap-3 border-b border-line-2 py-5 first:pt-2 last:border-b-0">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="grid min-w-0 gap-1">
          <h3 className="font-display text-[19px] leading-snug font-semibold">
            <Link
              to={workspaceHref(topic.slug, DEFAULT_LENS, EMPTY_PARAMS)}
              className="text-ink no-underline hover:underline"
            >
              {topic.topic}
            </Link>
          </h3>
          <p className="text-[13px] text-muted">
            <VersionLine version={topic.version} generatedAt={topic.generated_at} />
          </p>
        </div>
        <Readout
          small
          items={[
            { label: "papers", value: topic.paper_count },
            ...(model === undefined
              ? []
              : [
                  { label: "themes", value: themes.length },
                  {
                    label: "years",
                    value:
                      span === null
                        ? "Not stated"
                        : span[0] === span[1]
                          ? span[0]
                          : `${String(span[0])}–${String(span[1])}`,
                  },
                ]),
          ]}
        />
      </div>

      {model !== undefined && (
        <>
          <SignatureStrip model={model} label={`Papers by theme in ${topic.topic}`} />
          <ul
            aria-label={`Largest themes in ${topic.topic}`}
            className="flex flex-wrap gap-x-4 gap-y-1 text-[13px]"
          >
            {themes.slice(0, THEMES_SHOWN).map((theme) => (
              <li
                key={theme.id}
                className="flex max-w-full min-w-0 items-center gap-1.5"
                title={theme.title}
              >
                <Swatch className={themeSwatch(theme.rank)} />
                <span className="truncate">{model.shortTitle.get(theme.id) ?? theme.title}</span>
              </li>
            ))}
            {themes.length > THEMES_SHOWN && (
              <li className="text-muted">and {themes.length - THEMES_SHOWN} more</li>
            )}
            {builtByRule(model.doc) && <li className="text-muted italic">names built by rule</li>}
          </ul>
        </>
      )}
      {model === undefined && doc?.error != null && (
        <p className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
          The details of this landscape could not be loaded.
          <button
            type="button"
            onClick={doc.retry}
            className="cursor-pointer text-accent underline"
          >
            Try again<span className="sr-only">: {topic.topic}</span>
          </button>
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted">
          {topic.paper_count < SMALL && (
            <span className="inline-flex items-center gap-1 text-ink">
              <Info size={13} aria-hidden="true" />
              Small landscape: {plural(topic.paper_count, "paper")}
            </span>
          )}
          {model !== undefined && (
            <>
              <span>
                {usableCount(model.doc)} of {model.doc.papers.length} usable
              </span>
              <span>{plural(model.doc.open_problems.length, "open problem")}</span>
            </>
          )}
        </p>
        <LandscapeActions
          slug={topic.slug}
          topic={topic.topic}
          lessonsDone={lessonsDone}
          size="sm"
        />
      </div>
    </li>
  );
}
