/**
 * What this tab knows about the builds it started or joined: the cancel token and whether the
 * request joined a build already in flight.
 *
 * The cancel token is a capability, so it lives only here: a module-level map in memory. It is
 * never written to localStorage, sessionStorage, a cookie or the URL, is never rendered or
 * logged, and is gone after a reload (so only the tab that started a build can cancel it). The
 * map is not exported; callers get the token only through `cancelTokenFor`, for the one request
 * that sends it.
 */
interface BuildSession {
  cancelToken: string | null;
  joined: boolean;
}

const sessions = new Map<string, BuildSession>();

/** Remembers the answer to `POST /api/landscapes` for a job. A null token never erases one. */
export function rememberBuild(
  jobId: string,
  answer: { cancelToken: string | null; joined: boolean },
): void {
  const cancelToken = answer.cancelToken ?? sessions.get(jobId)?.cancelToken ?? null;
  // A tab that holds the token started the build; it did not join it.
  sessions.set(jobId, { cancelToken, joined: cancelToken === null && answer.joined });
}

export function holdsCancelToken(jobId: string): boolean {
  return sessions.get(jobId)?.cancelToken != null;
}

/** True when this tab asked for a topic whose build was already running. */
export function joinedBuild(jobId: string): boolean {
  return sessions.get(jobId)?.joined === true;
}

/** The token, for the one DELETE that sends it. */
export function cancelTokenFor(jobId: string): string | null {
  return sessions.get(jobId)?.cancelToken ?? null;
}

/** Drops what this tab knows about a job (it is over, or a test is starting fresh). */
export function forgetBuild(jobId: string): void {
  sessions.delete(jobId);
}

export function forgetAllBuilds(): void {
  sessions.clear();
}
