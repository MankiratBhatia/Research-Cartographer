import { useQuery } from "@tanstack/react-query";
import { healthQuery, topicsQuery } from "../../api/queries";
import type { HealthResponse } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { generationBadge, TONE_CLASSES } from "../../features/status/generationBadge";
import { workspaceHref, EMPTY_PARAMS, DEFAULT_LENS } from "../../features/workspace/workspaceUrl";
import { Link } from "react-router";

/**
 * Temporary start page (the Atlas replaces it in C4): the API's build state, using the same
 * `generationBadge` rule as the app bar so the two always agree, and links into the stored
 * landscapes.
 */
export function FoundationHome() {
  return (
    <PageContainer>
      <div className="grid gap-8">
        <section className="grid max-w-2xl gap-3" aria-labelledby="home-title">
          <p className="font-display text-[11px] font-semibold tracking-[0.1em] text-muted uppercase">
            Foundation build
          </p>
          <h1 id="home-title" className="text-4xl leading-tight font-bold">
            Maps of research fields, from cited evidence
          </h1>
          <p className="text-[17px] text-muted">
            NOVARA turns stored arXiv landscapes into themes, key papers and open problems. The
            Atlas and the landscape workspace arrive in the next checkpoints.
          </p>
        </section>
        <div className="grid gap-4 md:grid-cols-2">
          <ApiStatus />
          <StoredLandscapes />
        </div>
      </div>
    </PageContainer>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section
      className="grid content-start gap-3 rounded-card border border-line bg-surface p-5"
      aria-label={title}
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/**
 * Where a new build's model replies would come from. This says nothing about the stored
 * landscapes (whose coverage statement says which text a model wrote); unknown values fail
 * closed rather than reading as "live".
 */
function replySource(health: HealthResponse): string {
  switch (health.generation.llm_replies) {
    case "fixtures":
      return "Recorded fixtures";
    case "live":
      return health.generation.available ? "Live provider" : "Live provider (unused while paused)";
    default:
      return "Unknown";
  }
}

function ApiStatus() {
  const health = useQuery(healthQuery());
  const badge = generationBadge(health.isError ? undefined : health.data, health.isError);
  return (
    <Card title="API">
      {health.isPending && (
        <p role="status" className="text-muted">
          Checking the API…
        </p>
      )}
      {health.isError && <Failure error={health.error} onRetry={() => void health.refetch()} />}
      {health.isSuccess && (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-sm">
          <dt className="text-muted">Status</dt>
          <dd>Reachable, version {health.data.version}</dd>
          <dt className="text-muted">Builds</dt>
          <dd>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[12.5px] font-medium ${TONE_CLASSES[badge.tone]}`}
            >
              {badge.label}
            </span>
            {!health.data.generation.available && health.data.generation.detail && (
              <span className="mt-1 block text-muted">{health.data.generation.detail}</span>
            )}
          </dd>
          <dt className="text-muted">New-build replies</dt>
          <dd>{replySource(health.data)}</dd>
          <dt className="text-muted">Database</dt>
          <dd>{health.data.db}</dd>
          <dt className="text-muted">Details</dt>
          <dd>
            <Link to="/status">Full status</Link>
          </dd>
        </dl>
      )}
    </Card>
  );
}

function StoredLandscapes() {
  const topics = useQuery(topicsQuery());
  return (
    <Card title="Stored landscapes">
      {topics.isPending && (
        <p role="status" className="text-muted">
          Loading landscapes…
        </p>
      )}
      {topics.isError && <Failure error={topics.error} onRetry={() => void topics.refetch()} />}
      {topics.isSuccess && topics.data.length === 0 && (
        <p className="text-muted">No landscapes are stored yet.</p>
      )}
      {topics.isSuccess && topics.data.length > 0 && (
        <ul className="grid gap-1.5 text-sm">
          {topics.data.map((t) => (
            <li key={t.slug} className="flex justify-between gap-3">
              <Link to={workspaceHref(t.slug, DEFAULT_LENS, EMPTY_PARAMS)}>{t.topic}</Link>
              <span className="font-mono text-[12.5px] text-muted tabular-nums">
                {t.paper_count} papers · v{t.version}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
