import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { jobQuery } from "../../api/queries";
import { CEILING_MS, isFinal, pollDelay } from "./jobStatus";
import { useEffect } from "react";

/**
 * Polls one job with TanStack Query. The interval comes from `pollDelay` (the response's
 * `Retry-After`, else 2 s); polling stops on a final state, on a refusal, and after
 * `CEILING_MS`, when `ceilingReached` is true until `checkAgain` starts a new round.
 */
export function useJobPolling(jobId: string) {
  const [round, setRound] = useState(0);
  const [reachedRound, setReachedRound] = useState<string | null>(null);
  const roundKey = `${jobId}:${String(round)}`;
  const ceilingReached = reachedRound === roundKey;

  useEffect(() => {
    const timer = setTimeout(() => {
      setReachedRound(roundKey);
    }, CEILING_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [roundKey]);

  const query = useQuery({
    ...jobQuery(jobId),
    refetchInterval: (q) => (ceilingReached ? false : pollDelay(q.state.data, q.state.error)),
  });

  const job = query.data?.job;
  const stopped = job !== undefined && isFinal(job.status);
  // The last poll failed and `pollDelay` will not schedule another (a refusal such as a 4xx).
  const pollingStopped =
    !stopped && !ceilingReached && query.isError && pollDelay(query.data, query.error) === false;

  return {
    query,
    job,
    ceilingReached: ceilingReached && !stopped,
    pollingStopped,
    checkAgain: () => {
      setRound((r) => r + 1);
      void query.refetch();
    },
  };
}
