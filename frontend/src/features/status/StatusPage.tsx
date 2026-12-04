import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { healthQuery } from "../../api/queries";
import type { HealthResponse } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { useDocumentTitle } from "../../components/ui/useDocumentTitle";
import { generationBadge, TONE_CLASSES } from "./generationBadge";

type Check = HealthResponse["db"];

const DATABASE: Record<Check, string> = {
  ok: "Working. The database is at the schema this version of the API expects.",
  degraded: "Reachable, but at a different schema version than this API expects.",
  unavailable: "Cannot be read. Stored landscapes may not load.",
  unchecked: "Not checked.",
};

const EMBEDDER: Record<Check, string> = {
  ok: "Ready. The embedding model's files are cached, so a build would not need to download them.",
  degraded: "Reported as degraded by the API.",
  unavailable: "Not ready. A build would have to download the embedding model first.",
  unchecked: "Not checked.",
};

const WORKER: Record<HealthResponse["worker"], string> = {
  running: "Running inside the API process, so accepted builds are carried out.",
  stopped: "Stopped. Builds that were accepted will not run until it restarts.",
  external:
    "Not run by this API process. A worker started separately cannot be seen from here, so its state is unknown.",
};

const REPLIES: Record<HealthResponse["generation"]["llm_replies"], string> = {
  live: "Live provider. A new build would send requests to a language model.",
  fixtures:
    "Recorded fixtures. A new build would replay saved replies, so its text is not live model output.",
};

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 border-b border-line-2 py-3 last:border-b-0 sm:grid-cols-[11rem_1fr] sm:gap-4">
      <dt className="font-medium text-ink">{term}</dt>
      <dd className="text-muted">{children}</dd>
    </div>
  );
}

function Generation({ health }: { health: HealthResponse }) {
  const g = health.generation;
  const badge = generationBadge(health, false);
  return (
    <>
      <p>
        <span
          className={`inline-flex rounded-full px-2.5 py-0.5 text-[12.5px] font-medium ${TONE_CLASSES[badge.tone]}`}
        >
          {badge.label}
        </span>
      </p>
      {!g.available && (
        <>
          {g.title && <p className="mt-1 text-ink">{g.title}</p>}
          {g.detail && <p>{g.detail}</p>}
          {g.reason && (
            <p className="mt-1 font-mono text-[12.5px]">
              Reason code: <span>{g.reason}</span>
            </p>
          )}
        </>
      )}
      {g.available && (
        <p className="mt-1">
          A request for a topic with no stored landscape starts a build, which you can follow on its
          own page. A topic that already has one opens it instead.
        </p>
      )}
    </>
  );
}

/** Health in plain words, and what Development Mode means for a visitor. */
export function StatusPage() {
  useDocumentTitle("Status");
  const health = useQuery(healthQuery());

  return (
    <PageContainer>
      <div className="grid max-w-3xl gap-6">
        <header className="grid gap-2">
          <h1 className="text-3xl font-bold">Status</h1>
          <p className="text-muted">
            What the NOVARA service can do right now. Stored landscapes can always be read; this
            page is about building new ones.
          </p>
        </header>

        {health.isPending && (
          <p role="status" className="text-muted">
            Checking the API…
          </p>
        )}
        {health.isError && <Failure error={health.error} onRetry={() => void health.refetch()} />}

        {health.isSuccess && (
          <section
            aria-label="Service health"
            className="rounded-card border border-line bg-surface px-5 py-2"
          >
            <dl>
              <Row term="API">
                Reachable. Version {health.data.version}, {health.data.environment} environment.
              </Row>
              <Row term="Database">{DATABASE[health.data.db]}</Row>
              <Row term="Embedding model">{EMBEDDER[health.data.embedder]}</Row>
              <Row term="Worker">{WORKER[health.data.worker]}</Row>
              <Row term="New builds">
                <Generation health={health.data} />
              </Row>
              <Row term="Build replies">{REPLIES[health.data.generation.llm_replies]}</Row>
            </dl>
            <p className="pb-2">
              <button
                type="button"
                onClick={() => void health.refetch()}
                disabled={health.isFetching}
                className="cursor-pointer rounded-control border border-line bg-surface px-3 py-1 text-sm text-ink disabled:cursor-wait disabled:opacity-60"
              >
                {health.isFetching ? "Checking…" : "Check again"}
              </button>
            </p>
          </section>
        )}

        {health.isSuccess && !health.data.generation.available && (
          <section aria-labelledby="dev-mode" className="grid gap-2">
            <h2 id="dev-mode" className="text-lg font-semibold">
              About paused builds
            </h2>
            <p className="text-muted">
              Building a landscape searches arXiv and asks a language model to extract and write
              text, which costs money. While that is switched off, as in Development Mode, NOVARA
              shows only the landscapes already stored and refuses new topics, though a topic the
              server already holds a landscape for (the same name, or a name it knows as an alias of
              that topic) still opens. Nothing you do on this site starts a build. Reading and
              exploring stored landscapes works the same either way.
            </p>
            <p className="text-muted">
              Each landscape&apos;s coverage statement says which of its text a model wrote and
              which is a fixed fallback; this page does not describe stored landscapes.
            </p>
          </section>
        )}
      </div>
    </PageContainer>
  );
}
