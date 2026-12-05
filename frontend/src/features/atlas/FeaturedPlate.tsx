import { Info } from "lucide-react";
import { Link } from "react-router";
import type { TopicSummary } from "../../api/types";
import { builtByRule, coverageStatement, usableCount, yearSpan } from "../../data/atlasModel";
import { Eyebrow } from "../../design/primitives";
import { Failure } from "../../components/ui/Failure";
import { SignatureStrip, ThemeBars } from "../../visuals/charts";
import { workspaceHref, EMPTY_PARAMS } from "../workspace/workspaceUrl";
import { LandscapeActions } from "./LandscapeActions";
import { Readout, VersionLine } from "./Readout";
import type { AtlasDoc } from "./useAtlasModels";

/**
 * The featured landscape: the one this browser opened last, else the largest. Its readout,
 * signature and themes come from the landscape document; the three ways in lead the plate.
 */
export function FeaturedPlate({
  topic,
  reason,
  doc,
  lessonsDone,
}: {
  topic: TopicSummary;
  reason: "recent" | "largest";
  doc: AtlasDoc | undefined;
  lessonsDone: number;
}) {
  const model = doc?.model;
  const span = model === undefined ? null : yearSpan(model);
  return (
    <section
      aria-labelledby="plate-title"
      className="grid grid-cols-[minmax(0,1fr)] gap-5 rounded-card border border-line bg-surface p-5 sm:p-6"
    >
      <header className="grid gap-1.5">
        <Eyebrow>
          {reason === "recent" ? "Last opened in this browser" : "Largest landscape"}
        </Eyebrow>
        <h2 id="plate-title" className="font-display text-[28px] leading-tight font-semibold">
          <Link
            to={workspaceHref(topic.slug, "learn", EMPTY_PARAMS)}
            className="text-ink no-underline hover:underline"
          >
            {topic.topic}
          </Link>
        </h2>
        <p className="text-[13.5px] text-muted">
          <VersionLine version={topic.version} generatedAt={topic.generated_at} />
        </p>
      </header>

      <LandscapeActions slug={topic.slug} topic={topic.topic} lessonsDone={lessonsDone} />

      {model === undefined && doc?.error != null && (
        <Failure error={doc.error} onRetry={doc.retry} />
      )}
      {model === undefined && doc?.error == null && (
        <p role="status" className="text-sm text-muted">
          Loading the landscape…
        </p>
      )}
      {model !== undefined && (
        <>
          <Readout
            items={[
              { label: "papers", value: model.doc.papers.length },
              { label: "usable", value: usableCount(model.doc) },
              { label: "themes", value: model.themes.length },
              {
                label: "years",
                value:
                  span === null
                    ? "Not stated"
                    : span[0] === span[1]
                      ? span[0]
                      : `${String(span[0])}–${String(span[1])}`,
              },
              { label: "open problems", value: model.doc.open_problems.length },
            ]}
          />
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-8">
            <div className="grid content-start gap-2">
              <Eyebrow>Papers by theme</Eyebrow>
              <SignatureStrip model={model} label={`Papers by theme in ${topic.topic}`} />
              <ThemeBars model={model} label={`Theme sizes in ${topic.topic}`} />
            </div>
            <div className="grid content-start gap-2 text-[13.5px] text-muted">
              <Eyebrow>Where the text comes from</Eyebrow>
              {coverageStatement(model.doc) !== null && (
                <p className="m-0 text-ink">{coverageStatement(model.doc)}</p>
              )}
              {builtByRule(model.doc) && (
                <p className="m-0 flex items-start gap-1.5">
                  <Info size={14} aria-hidden="true" className="mt-0.5 flex-none" />
                  This landscape&rsquo;s theme names and overview are built by rule; no model wrote
                  them.
                </p>
              )}
            </div>
          </div>
          <p className="m-0 text-[13px] text-muted">
            The course&rsquo;s background and examples come from a primer drafted with an AI
            assistant and not yet reviewed; its quotes are the papers&rsquo; own words. The course
            page says so too.
          </p>
        </>
      )}
    </section>
  );
}
