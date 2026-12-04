import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { isApiError } from "../../api/errors";
import { createLandscape, healthQuery, topicsQuery } from "../../api/queries";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { useDocumentTitle } from "../../components/ui/useDocumentTitle";
import { rememberBuild } from "../build/buildSessions";
import { isJobId } from "../build/jobStatus";
import { DEFAULT_LENS, EMPTY_PARAMS, isValidSlug, workspaceHref } from "../workspace/workspaceUrl";
import { ConfirmBuildDialog } from "./ConfirmBuildDialog";
import { LandscapeCard } from "./LandscapeCard";
import { PausedNotice } from "./PausedNotice";
import { blockMapping, clearBlock, currentBlock, type RateBlock } from "./rateLimit";
import { exactTopic, filterTopics, TOPIC_MAX, validateTopic } from "./topicMatch";

const EXAMPLES = 4;

function minutes(seconds: number): string {
  if (seconds < 90) return `${String(Math.max(1, Math.round(seconds)))} seconds`;
  const m = Math.round(seconds / 60);
  return m === 1 ? "about a minute" : `about ${String(m)} minutes`;
}

/**
 * The Atlas (`/`): search the stored landscapes, open one, or ask for a topic that is not
 * stored. Opening a stored landscape never sends a request that could build. "Map this topic"
 * always asks the server (`POST /api/landscapes`), which is the authority: it answers 200 for a
 * topic that already has a landscape (an alias of a stored one too), even while builds are
 * paused.
 */
export function Atlas() {
  useDocumentTitle("Atlas");
  const navigate = useNavigate();
  const topics = useQuery(topicsQuery());
  const health = useQuery(healthQuery());
  const inputId = useId();
  const client = useQueryClient();
  const [params] = useSearchParams();
  // `/?topic=` prefills the box (the Build page's "Try again"); it is plain text, length-checked,
  // and never submitted by itself.
  const [text, setText] = useState(() => {
    const prefill = params.get("topic");
    return prefill !== null && prefill.length <= TOPIC_MAX ? prefill : "";
  });
  const [checking, setChecking] = useState(false);
  const [inputError, setInputError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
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

  const all = topics.data ?? [];
  // After a refused request the notice points at the stored landscapes, so show them all.
  const filtering = text.trim() !== "" && !map.isError;
  const shown = filtering ? filterTopics(all, text) : all;
  const exact = exactTopic(all, text);
  const blocked = block !== null;

  /**
   * What happens to a valid topic, for both Submit and a retry: open a stored landscape when the
   * freshly loaded list has an exact match (never a POST); otherwise ask the server, after a
   * confirmation unless a fresh health answer says it cannot start a build. If the list cannot
   * be loaded the server is asked; if health cannot be read, the person is asked to confirm.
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
      const fresh = await client
        .fetchQuery({ ...healthQuery(), staleTime: 0 })
        .catch(() => undefined);
      if (fresh !== undefined && !fresh.generation.available) map.mutate(topic);
      else setConfirming(topic);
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

  return (
    <PageContainer>
      <div className="grid gap-8">
        <section className="grid max-w-2xl gap-3" aria-labelledby="atlas-title">
          <p className="font-display text-[11px] font-semibold tracking-[0.1em] text-muted uppercase">
            Atlas
          </p>
          <h1 id="atlas-title" className="text-4xl leading-tight font-bold">
            Maps of research fields, from cited evidence
          </h1>
          <p className="text-[17px] text-muted">Open a stored landscape, or name a topic to map.</p>
        </section>

        <form
          onSubmit={onSubmit}
          noValidate
          className="grid max-w-2xl gap-3"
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
              className="min-w-0 flex-1 rounded-control border border-line bg-surface px-3 py-2 text-ink placeholder:text-muted"
            />
            <button
              type="submit"
              disabled={text.trim() === "" || map.isPending || checking || blocked}
              className="cursor-pointer rounded-control border border-accent bg-accent px-4 py-2 font-medium text-accent-ink disabled:cursor-not-allowed disabled:opacity-60"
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
                  className="cursor-pointer rounded-full border border-line bg-surface px-3 py-1 text-ink"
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
          {!refused && generation !== undefined && !generation.available && (
            <p className="text-sm text-muted">
              {generation.detail ?? generation.title ?? "New builds are not available right now."}
            </p>
          )}
        </form>

        {problem !== null && refused && (
          <PausedNotice title={problem.title} detail={problem.detail} />
        )}
        {block !== null && (
          <section
            role="status"
            aria-label="Too many requests"
            className="grid max-w-2xl gap-1 rounded-card border border-warn/30 bg-warn-soft px-4 py-3 text-sm"
          >
            <p>{block.detail ?? "Too many new landscapes were requested."}</p>
            <p className="text-muted">
              You can try again in {minutes(block.seconds)}. The button is off until then.
            </p>
          </section>
        )}
        {error !== null && !refused && !rateLimited && (
          <div className="max-w-2xl">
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

        <section aria-labelledby="landscapes-title" className="grid gap-4">
          <h2 id="landscapes-title" className="text-xl font-semibold">
            Stored landscapes
          </h2>
          {topics.isPending && (
            <p role="status" className="text-muted">
              Loading landscapes…
            </p>
          )}
          {topics.isError && <Failure error={topics.error} onRetry={() => void topics.refetch()} />}
          {topics.isSuccess && all.length === 0 && (
            <p className="text-muted">No landscapes are stored yet.</p>
          )}
          {topics.isSuccess && all.length > 0 && (
            <>
              <p role="status" className="text-sm text-muted">
                {!filtering
                  ? `${String(all.length)} ${all.length === 1 ? "landscape" : "landscapes"}`
                  : `${String(shown.length)} of ${String(all.length)} match`}
              </p>
              {shown.length === 0 ? (
                <p className="text-muted">No stored landscape matches what you typed.</p>
              ) : (
                <ul className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {shown.map((t) => (
                    <LandscapeCard key={t.slug} topic={t} />
                  ))}
                </ul>
              )}
            </>
          )}
        </section>
      </div>
      <ConfirmBuildDialog
        topic={confirming}
        health={health.data}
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
