import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { isApiError } from "../../api/errors";
import { createLandscape, healthQuery, topicsQuery } from "../../api/queries";
import type { HealthResponse } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { useDocumentTitle } from "../../components/ui/useDocumentTitle";
import {
  featuredTopic,
  parseProblemFilter,
  parseSort,
  problemsAcross,
  sortTopics,
  type AtlasSort,
} from "../../data/atlasModel";
import { buttonClass } from "../../design/classes";
import { Eyebrow } from "../../design/primitives";
import { readRecent } from "../../lib/recent";
import { BROWSER } from "../../lib/storage";
import { doneCount } from "../learn/progress";
import { rememberBuild } from "../build/buildSessions";
import { isJobId } from "../build/jobStatus";
import { DEFAULT_LENS, EMPTY_PARAMS, isValidSlug, workspaceHref } from "../workspace/workspaceUrl";
import { ConfirmBuildDialog } from "./ConfirmBuildDialog";
import { FeaturedPlate } from "./FeaturedPlate";
import { PausedNotice } from "./PausedNotice";
import { ProblemsAcross } from "./ProblemsAcross";
import { RegisterRow, SortSwitch } from "./Register";
import { blockMapping, clearBlock, currentBlock, type RateBlock } from "./rateLimit";
import { exactTopic, filterTopics, TOPIC_MAX, validateTopic } from "./topicMatch";
import { useAtlasModels } from "./useAtlasModels";
import { YourWork } from "./YourWork";

const EXAMPLES = 4;

function minutes(seconds: number): string {
  if (seconds < 90) return `${String(Math.max(1, Math.round(seconds)))} seconds`;
  const m = Math.round(seconds / 60);
  return m === 1 ? "about a minute" : `about ${String(m)} minutes`;
}

const plural = (n: number, one: string) => `${String(n)} ${n === 1 ? one : `${one}s`}`;
const NO_TOPICS: never[] = [];

/**
 * The Atlas (`/`, R5.3): the statement and search, the featured landscape, the register of all
 * stored landscapes, open problems across maps and what this browser remembers. Search opens a
 * stored landscape or asks for a topic that is not stored. Opening a stored landscape never
 * sends a request that could build. "Map this topic" always asks the server
 * (`POST /api/landscapes`), which is the authority: it answers 200 for a topic that already has
 * a landscape (an alias of a stored one too), even while builds are paused. It is asked only
 * after the person confirms, every time (the owner's decision in R5.3).
 *
 * The page's own state is in the address: `?topic=` (prefill), `?sort=`, `?problems=`.
 */
export function Atlas() {
  useDocumentTitle("Atlas");
  const navigate = useNavigate();
  const topics = useQuery(topicsQuery());
  const health = useQuery(healthQuery());
  const inputId = useId();
  const client = useQueryClient();
  const [params] = useSearchParams();
  const all = topics.data ?? NO_TOPICS;
  const { docs, models } = useAtlasModels(all);
  const sort = parseSort(params.get("sort"));
  const problemFilter = parseProblemFilter(params.get("problems"), all);
  // Read once per visit: what this browser opened and marked done (local only).
  const [recent] = useState(() => readRecent());
  const [persisted] = useState(() => BROWSER.available());
  const progress = useMemo(() => new Map(all.map((t) => [t.slug, doneCount(t.slug)])), [all]);
  // `/?topic=` prefills the box (the Build page's "Try again"); it is plain text, length-checked,
  // and never submitted by itself.
  const [text, setText] = useState(() => {
    const prefill = params.get("topic");
    return prefill !== null && prefill.length <= TOPIC_MAX ? prefill : "";
  });
  const [checking, setChecking] = useState(false);
  const [inputError, setInputError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [confirmHealth, setConfirmHealth] = useState<HealthResponse | undefined>(undefined);
  const [block, setBlock] = useState<RateBlock | null>(() => currentBlock());

  const map = useMutation({
    mutationFn: (topic: string) => createLandscape(topic),
    onSuccess: async (outcome) => {
      if (outcome.kind === "cached") {
        const slug = outcome.landscape.slug;
        if (!isValidSlug(slug)) return;
        // The workspace looks the landscape up in /api/topics: refresh the list first, so a
        // landscape the list did not have yet (an alias, a variant spelling) is found.
        await client.fetchQuery({ ...topicsQuery(), staleTime: 0 }).catch(() => undefined);
        void navigate(workspaceHref(slug, DEFAULT_LENS, EMPTY_PARAMS));
        return;
      }
      const accepted = outcome.job;
      if (!isJobId(accepted.job_id)) return;
      rememberBuild(accepted.job_id, {
        cancelToken: accepted.cancel_token ?? null,
        joined: accepted.joined,
      });
      void navigate(`/build/${accepted.job_id}`);
    },
    onError: (error) => {
      if (isApiError(error) && error.code === "RATE_LIMITED") {
        setBlock(blockMapping(error.retryAfter, error.detail));
      }
    },
  });

  // The Retry-After wait: the action stays disabled until it is over, then the notice clears.
  const { reset } = map;
  const blockUntil = block?.until ?? null;
  useEffect(() => {
    if (blockUntil === null) return;
    const timer = setTimeout(
      () => {
        clearBlock();
        setBlock(null);
        reset();
      },
      Math.max(0, blockUntil - Date.now()),
    );
    return () => {
      clearTimeout(timer);
    };
  }, [blockUntil, reset]);

  // After a refused request the notice points at the stored landscapes, so show them all.
  const filtering = text.trim() !== "" && !map.isError;
  const shown = filtering ? filterTopics(all, text) : all;
  const exact = exactTopic(all, text);
  const blocked = block !== null;

  /**
   * What happens to a valid topic, for both Submit and a retry: open a stored landscape when the
   * freshly loaded list has an exact match (never a POST); otherwise ask the server, after a
   * confirmation, always (even while health says builds are paused, since that can change
   * before the request). If the list cannot be loaded the server is asked, after confirmation.
   */
  async function start(topic: string) {
    setChecking(true);
    try {
      const stored = await client.fetchQuery(topicsQuery()).catch(() => undefined);
      const match = stored === undefined ? undefined : exactTopic(stored, topic);
      if (match !== undefined) {
        void navigate(workspaceHref(match.slug, DEFAULT_LENS, EMPTY_PARAMS));
        return;
      }
      // Read health afresh so the dialog describes the server as it is now; if that read fails
      // the dialog says nothing about the server's state rather than repeat an older answer.
      const fresh = await client
        .fetchQuery({ ...healthQuery(), staleTime: 0 })
        .catch(() => undefined);
      setConfirmHealth(fresh);
      setConfirming(topic);
    } finally {
      setChecking(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    const input = validateTopic(text);
    if (!input.ok) {
      setInputError(input.message);
      return;
    }
    setInputError(null);
    void start(input.topic);
  }

  const error = map.error;
  const problem = isApiError(error) ? error : null;
  const refused = problem?.isGenerationUnavailable === true;
  const rateLimited = problem?.code === "RATE_LIMITED";
  const generation = health.data?.generation;

  const shownSorted = sortTopics(shown, sort, models);
  const featured = featuredTopic(all, recent);
  const problems = problemsAcross(sortTopics(all, sort, models), models);
  const docsPending = all.some((t) => docs.get(t.slug)?.pending === true);
  // A total that silently left a landscape out would mislead, so it waits for every document.
  const docsFailed = all.some((t) => docs.get(t.slug)?.error != null);
  const papersStored = all.reduce((sum, t) => sum + t.paper_count, 0);
  // The health answer's pause, unless the server's own refusal is already shown.
  const paused = !refused && generation !== undefined && !generation.available;

  /** The Atlas address with one of its parameters changed (the others kept). */
  function atlasHref(change: { sort?: AtlasSort; problems?: string | null }): string {
    const next = new URLSearchParams();
    const prefill = params.get("topic");
    if (prefill !== null && prefill.length <= TOPIC_MAX) next.set("topic", prefill);
    const s2 = change.sort ?? sort;
    if (s2 !== "recent") next.set("sort", s2);
    const p2 = change.problems === undefined ? problemFilter : change.problems;
    if (p2 !== null) next.set("problems", p2);
    const q = next.toString();
    return q === "" ? "/" : `/?${q}`;
  }

  return (
    <PageContainer>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-12">
        <section className="grid grid-cols-[minmax(0,1fr)] gap-5" aria-labelledby="atlas-title">
          <div className="grid max-w-3xl gap-3">
            <Eyebrow>Atlas</Eyebrow>
            <h1
              id="atlas-title"
              className="font-display text-[34px] leading-[1.15] font-semibold sm:text-[42px]"
            >
              Understand a research field, one step at a time
            </h1>
            <p className="text-[17px] text-muted">
              Each landscape gathers a few dozen arXiv papers on one topic. Start with its course:
              lessons in order, at three levels, with the papers&rsquo; own sentences as evidence.
              Then tour the field or open the map.
            </p>
          </div>

          <form
            onSubmit={onSubmit}
            noValidate
            className="grid max-w-3xl gap-3"
            aria-label="Find or map a topic"
          >
            <label htmlFor={inputId} className="font-medium">
              Research topic
            </label>
            <div className="flex flex-wrap gap-2">
              <input
                id={inputId}
                type="search"
                value={text}
                maxLength={TOPIC_MAX}
                autoComplete="off"
                placeholder="For example, retrieval-augmented generation"
                aria-describedby={inputError === null ? undefined : `${inputId}-error`}
                aria-invalid={inputError !== null}
                onChange={(event) => {
                  setText(event.target.value);
                  setInputError(null);
                  if (!blocked) map.reset();
                }}
                className="h-11 min-w-0 flex-1 rounded-control border border-line bg-surface px-3 text-[16px] text-ink placeholder:text-muted"
              />
              <button
                type="submit"
                disabled={text.trim() === "" || map.isPending || checking || blocked}
                className={`${buttonClass("primary")} h-11 px-4`}
              >
                {exact !== undefined ? "Open landscape" : "Map this topic"}
              </button>
            </div>
            {inputError !== null && (
              <p id={`${inputId}-error`} role="alert" className="text-sm text-bad">
                {inputError}
              </p>
            )}
            {topics.isSuccess && all.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-muted">Examples:</span>
                {all.slice(0, EXAMPLES).map((t) => (
                  <button
                    key={t.slug}
                    type="button"
                    onClick={() => {
                      setText(t.topic);
                      setInputError(null);
                      if (!blocked) map.reset();
                      document.getElementById(inputId)?.focus();
                    }}
                    className="cursor-pointer rounded-full border border-line bg-surface px-3 py-1 text-ink hover:bg-tone-2"
                  >
                    {t.topic}
                  </button>
                ))}
              </div>
            )}
            {(map.isPending || checking) && (
              <p role="status" className="text-sm text-muted">
                Asking the server…
              </p>
            )}
          </form>

          {(all.length > 0 || paused) && (
            <p className="flex flex-wrap gap-x-5 gap-y-1 text-[13.5px] text-muted">
              {all.length > 0 && (
                <>
                  <span>
                    <strong className="font-mono text-ink tabular-nums">{all.length}</strong>{" "}
                    {all.length === 1 ? "landscape" : "landscapes"}
                  </span>
                  <span>
                    <strong className="font-mono text-ink tabular-nums">{papersStored}</strong>{" "}
                    papers across landscapes
                  </span>
                </>
              )}
              {all.length > 0 && !docsPending && !docsFailed && (
                <span>
                  <strong className="font-mono text-ink tabular-nums">{problems.length}</strong>{" "}
                  open problems
                </span>
              )}
              {paused && (
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="inline-block size-2 rounded-full bg-warn" />
                  {generation.detail ??
                    generation.title ??
                    "New builds are not available right now."}
                </span>
              )}
            </p>
          )}

          {problem !== null && refused && (
            <div className="max-w-3xl">
              <PausedNotice title={problem.title} detail={problem.detail} />
            </div>
          )}
          {block !== null && (
            <section
              role="status"
              aria-label="Too many requests"
              className="grid max-w-3xl gap-1 rounded-card border border-warn/30 bg-warn-soft px-4 py-3 text-sm"
            >
              <p>{block.detail ?? "Too many new landscapes were requested."}</p>
              <p className="text-muted">
                You can try again in {minutes(block.seconds)}. The button is off until then.
              </p>
            </section>
          )}
          {error !== null && !refused && !rateLimited && (
            <div className="max-w-3xl">
              <Failure
                error={error}
                onRetry={() => {
                  const input = validateTopic(text);
                  if (input.ok) void start(input.topic);
                  else map.reset();
                }}
              />
            </div>
          )}
        </section>

        {topics.isPending && (
          <p role="status" className="text-muted">
            Loading landscapes…
          </p>
        )}
        {topics.isError && <Failure error={topics.error} onRetry={() => void topics.refetch()} />}

        {featured !== null && !filtering && (
          <FeaturedPlate
            topic={featured.topic}
            reason={featured.reason}
            doc={docs.get(featured.topic.slug)}
            lessonsDone={progress.get(featured.topic.slug) ?? 0}
          />
        )}

        {topics.isSuccess && (
          <section
            aria-labelledby="landscapes-title"
            className="grid grid-cols-[minmax(0,1fr)] gap-3"
          >
            <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
              <div className="grid gap-1">
                <h2 id="landscapes-title" className="font-display text-2xl font-semibold">
                  Stored landscapes
                </h2>
                {all.length > 0 && (
                  <p role="status" className="text-sm text-muted">
                    {!filtering
                      ? plural(all.length, "landscape")
                      : `${String(shown.length)} of ${String(all.length)} match`}
                  </p>
                )}
              </div>
              {all.length > 1 && (
                <SortSwitch sort={sort} hrefFor={(key) => atlasHref({ sort: key })} />
              )}
            </div>
            {all.length === 0 && <p className="text-muted">No landscapes are stored yet.</p>}
            {all.length > 0 && shown.length === 0 && (
              <p className="text-muted">No stored landscape matches what you typed.</p>
            )}
            {shownSorted.length > 0 && (
              <ul aria-label="Stored landscapes" className="grid grid-cols-[minmax(0,1fr)]">
                {shownSorted.map((t) => (
                  <RegisterRow
                    key={t.slug}
                    topic={t}
                    doc={docs.get(t.slug)}
                    lessonsDone={progress.get(t.slug) ?? 0}
                  />
                ))}
              </ul>
            )}
          </section>
        )}

        {topics.isSuccess && all.length > 0 && (
          <ProblemsAcross
            topics={sortTopics(all, sort, models)}
            problems={problems}
            filter={problemFilter}
            hrefFor={(slug) => atlasHref({ problems: slug })}
            pending={docsPending}
          />
        )}

        {topics.isSuccess && all.length > 0 && (
          <YourWork topics={all} recent={recent} progress={progress} persisted={persisted} />
        )}
      </div>
      <ConfirmBuildDialog
        topic={confirming}
        health={confirmHealth}
        onClose={() => {
          setConfirming(null);
        }}
        onConfirm={() => {
          if (confirming !== null) map.mutate(confirming);
          setConfirming(null);
        }}
      />
    </PageContainer>
  );
}
