import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Circle, CircleDot, CircleSlash, CircleX } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { cancelJob, queryKeys, topicsQuery } from "../../api/queries";
import { isApiError, userMessage } from "../../api/errors";
import type { JobStatus } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { useDocumentTitle } from "../../components/ui/useDocumentTitle";
import { buttonClass } from "../../design/classes";
import { Eyebrow } from "../../design/primitives";
import { TOPIC_MAX } from "../atlas/topicMatch";
import { DEFAULT_LENS, EMPTY_PARAMS, isValidSlug, workspaceHref } from "../workspace/workspaceUrl";
import { cancelTokenFor, forgetBuild, holdsCancelToken, joinedBuild } from "./buildSessions";
import {
  detailCounts,
  isActive,
  isFinal,
  isJobId,
  STAGES,
  stagePercent,
  stageStates,
  type StageState,
} from "./jobStatus";
import { useJobPolling } from "./useJobPolling";

const STATUS_TEXT: Record<JobStatus["status"], string> = {
  queued: "Waiting to start",
  running: "Running",
  complete: "Complete",
  failed: "Failed",
  cancelled: "Cancelled",
};

const STATE_TEXT: Record<StageState, string> = {
  done: "Done",
  active: "In progress",
  todo: "Waiting",
  failed: "Stopped with an error",
  stopped: "Stopped",
};

const BUTTON = buttonClass("secondary", "sm");

/** The mark beside each stage; decorative, since the state is also written out. */
const STATE_MARK: Record<StageState, { icon: typeof Check; className: string }> = {
  done: { icon: Check, className: "text-ok" },
  active: { icon: CircleDot, className: "text-accent" },
  todo: { icon: Circle, className: "text-faint" },
  failed: { icon: CircleX, className: "text-bad" },
  stopped: { icon: CircleSlash, className: "text-muted" },
};

/** `/build/:jobId`: follows one build. A job id that is not a UUID is never requested. */
export function BuildPage() {
  const { jobId } = useParams();
  useDocumentTitle("Build");
  if (!isJobId(jobId)) {
    return (
      <PageContainer>
        <section className="grid max-w-xl gap-3" aria-labelledby="build-invalid">
          <h1 id="build-invalid" className="font-display text-2xl font-semibold">
            This build address is not valid
          </h1>
          <p className="text-muted">The address may be mistyped.</p>
          <p>
            <Link to="/">Go to the Atlas</Link>
          </p>
        </section>
      </PageContainer>
    );
  }
  return <BuildProgress jobId={jobId} />;
}

function BuildProgress({ jobId }: { jobId: string }) {
  const { query, job, ceilingReached, pollingStopped, checkAgain } = useJobPolling(jobId);

  // Not found, or any other refusal with nothing to show.
  if (job === undefined && query.isError) {
    const missing = isApiError(query.error) && query.error.status === 404;
    return (
      <PageContainer>
        {missing ? (
          <section className="grid max-w-xl gap-3" aria-labelledby="build-missing">
            <h1 id="build-missing" className="font-display text-2xl font-semibold">
              No build matches this address
            </h1>
            <p className="text-muted">
              The build may be old enough to have been removed, or the address may be mistyped.
            </p>
            <p>
              <Link to="/">Go to the Atlas</Link>
            </p>
          </section>
        ) : (
          <Failure error={query.error} onRetry={() => void query.refetch()} />
        )}
      </PageContainer>
    );
  }
  if (job === undefined) {
    return (
      <PageContainer>
        <p role="status" className="text-muted">
          Checking the build…
        </p>
      </PageContainer>
    );
  }
  return (
    <PageContainer>
      <BuildView
        job={job}
        jobId={jobId}
        refreshFailed={query.isError ? query.error : null}
        ceilingReached={ceilingReached}
        pollingStopped={pollingStopped}
        checkAgain={checkAgain}
      />
    </PageContainer>
  );
}

function BuildView({
  job,
  jobId,
  refreshFailed,
  ceilingReached,
  pollingStopped,
  checkAgain,
}: {
  job: JobStatus;
  jobId: string;
  refreshFailed: unknown;
  ceilingReached: boolean;
  pollingStopped: boolean;
  checkAgain: () => void;
}) {
  const active = isActive(job.status);
  const states = stageStates(job);
  const counts = detailCounts(job.stage_detail);

  useEffect(() => {
    // Once a build is over the token is useless; drop it.
    if (isFinal(job.status)) forgetBuild(jobId);
  }, [job.status, jobId]);

  return (
    <div className="grid max-w-2xl gap-6">
      <header className="grid gap-2">
        <Eyebrow>Build</Eyebrow>
        <h1 className="font-display text-[32px] leading-tight font-semibold">{job.topic}</h1>
        <p className="text-muted">
          Status: <strong className="text-ink">{STATUS_TEXT[job.status]}</strong>
        </p>
      </header>

      {job.status === "complete" && <Complete job={job} />}
      {job.status === "failed" && (
        <section
          role="alert"
          aria-labelledby="build-failed"
          className="grid gap-2 rounded-card border border-bad/30 bg-bad-soft px-4 py-3"
        >
          <h2 id="build-failed" className="text-lg font-semibold">
            {job.error?.title ?? "The build failed"}
          </h2>
          <p>{job.error?.detail ?? "The build could not be completed."}</p>
          <TryAgain topic={job.topic} />
        </section>
      )}
      {job.status === "cancelled" && (
        <section
          role="status"
          aria-labelledby="build-cancelled"
          className="grid gap-2 rounded-card border border-line bg-surface px-4 py-3"
        >
          <h2 id="build-cancelled" className="text-lg font-semibold">
            This build was cancelled
          </h2>
          <p className="text-muted">
            It stopped before it finished, so it produced no new landscape.
          </p>
          <TryAgain topic={job.topic} />
        </section>
      )}

      <section
        aria-label="Build stages"
        className="rounded-card border border-line bg-surface px-5 py-2"
      >
        <ol className="grid">
          {STAGES.map((stage, i) => {
            const state = states[i] ?? "todo";
            const mark = STATE_MARK[state];
            const Mark = mark.icon;
            return (
              <li
                key={stage.id}
                aria-current={state === "active" ? "step" : undefined}
                className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 border-b border-line-2 py-3 last:border-b-0"
              >
                <Mark
                  size={18}
                  aria-hidden="true"
                  className={`row-span-3 mt-0.5 ${mark.className}`}
                />
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium">{stage.label}</span>
                  <span className="text-[13px] text-muted">{STATE_TEXT[state]}</span>
                </div>
                <p className="text-sm text-muted">{stage.note}</p>
                {state === "active" && (
                  <p className="flex items-center gap-3 text-sm text-muted">
                    <progress
                      className="h-2 w-40 accent-accent"
                      max={100}
                      value={stagePercent(job.progress)}
                      aria-label={`${stage.label} progress`}
                    />
                    <span className="tabular-nums">
                      {stagePercent(job.progress)}% of this stage
                    </span>
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      </section>

      {counts.length > 0 && (
        <section aria-labelledby="build-counts" className="grid gap-2">
          <h2 id="build-counts" className="font-display text-lg font-semibold">
            Reported so far
          </h2>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 text-sm">
            {counts.map((c) => (
              <div key={c.label} className="contents">
                <dt className="text-muted">{c.label}</dt>
                <dd className="font-mono tabular-nums">{c.value}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {refreshFailed !== null && active && !pollingStopped && (
        <p role="status" className="text-sm text-muted">
          The last check failed. {userMessage(refreshFailed)} NOVARA will keep trying.
        </p>
      )}

      {refreshFailed !== null && pollingStopped && (
        <section
          role="status"
          aria-label="Checking stopped"
          className="grid gap-2 rounded-card border border-warn/30 bg-warn-soft px-4 py-3"
        >
          <p>NOVARA stopped checking this build. {userMessage(refreshFailed)}</p>
          <p>
            <button type="button" onClick={checkAgain} className={BUTTON}>
              Check again
            </button>
          </p>
        </section>
      )}

      {active && ceilingReached && (
        <section
          role="status"
          aria-label="Still running"
          className="grid gap-2 rounded-card border border-warn/30 bg-warn-soft px-4 py-3"
        >
          <p>
            This build is still running. NOVARA stopped checking automatically after 10 minutes.
          </p>
          <p>
            <button type="button" onClick={checkAgain} className={BUTTON}>
              Check again
            </button>
          </p>
        </section>
      )}

      {active && <CancelControl jobId={jobId} />}
    </div>
  );
}

/**
 * Back to the Atlas with the topic filled in (never submitted): the person goes through the
 * normal submit and confirmation. This page never starts a build itself.
 */
function TryAgain({ topic }: { topic: string }) {
  const prefill =
    topic.length > 0 && topic.length <= TOPIC_MAX ? `/?topic=${encodeURIComponent(topic)}` : "/";
  return (
    <p className="flex flex-wrap gap-2 pt-1">
      <Link to={prefill} className={buttonClass("primary", "sm")}>
        Try again
      </Link>
      <Link to="/" className={buttonClass("secondary", "sm")}>
        Back to the Atlas
      </Link>
    </p>
  );
}

/** The link to the finished landscape, and the move into it. */
function Complete({ job }: { job: JobStatus }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const slug = isValidSlug(job.slug) ? job.slug : null;
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (slug === null) return;
    let cancelled = false;
    const to = workspaceHref(slug, DEFAULT_LENS, EMPTY_PARAMS);
    // Refresh the stored landscapes first, so the workspace finds the new one on arrival.
    client
      .fetchQuery({ ...topicsQuery(), staleTime: 0 })
      .catch(() => {
        setFailed(true);
      })
      .finally(() => {
        if (!cancelled) void navigate(to, { replace: true });
      });
    return () => {
      cancelled = true;
    };
  }, [slug, client, navigate]);

  return (
    <section
      role="status"
      aria-labelledby="build-complete"
      className="grid gap-2 rounded-card border border-ok/30 bg-ok-soft px-4 py-3"
    >
      <h2 id="build-complete" className="text-lg font-semibold">
        The landscape is ready
      </h2>
      {slug === null ? (
        <p>The build finished, but its address is not one NOVARA can open.</p>
      ) : (
        <p>
          Opening it now.{" "}
          <Link to={workspaceHref(slug, DEFAULT_LENS, EMPTY_PARAMS)} className="underline">
            Open the landscape
          </Link>
        </p>
      )}
      {failed && (
        <p className="text-sm text-muted">The stored landscapes could not be refreshed first.</p>
      )}
    </section>
  );
}

/** Cancel, when this tab holds the token; otherwise a plain sentence about who can. */
function CancelControl({ jobId }: { jobId: string }) {
  const client = useQueryClient();
  const holds = holdsCancelToken(jobId);
  const joined = joinedBuild(jobId);
  const cancel = useMutation({
    mutationFn: async () => {
      const token = cancelTokenFor(jobId);
      if (token === null) throw new Error("no cancel token in this tab");
      await cancelJob(jobId, token);
    },
    // A 204 means the cancel was accepted; a 409 means the job ended meanwhile. Either way the
    // job's own status is the truth, so read it again.
    onSettled: () => client.invalidateQueries({ queryKey: queryKeys.job(jobId) }),
  });

  if (!holds) {
    return (
      <p className="text-sm text-muted">
        {joined
          ? "This build was already running when you asked for this topic, so you are following it, not running it. Only the request that started it can cancel it."
          : "Cancelling is only possible from the tab that started the build."}
      </p>
    );
  }
  return (
    <section aria-label="Cancel" className="grid gap-2">
      <p>
        <button
          type="button"
          className={BUTTON}
          disabled={cancel.isPending || cancel.isSuccess}
          onClick={() => {
            cancel.mutate();
          }}
        >
          Cancel build
        </button>
      </p>
      {cancel.isSuccess && (
        <p role="status" className="text-sm text-muted">
          Cancel requested. Waiting for the build to stop.
        </p>
      )}
      {cancel.isError && (
        <p role="alert" className="text-sm text-bad">
          {userMessage(cancel.error)}
        </p>
      )}
    </section>
  );
}
