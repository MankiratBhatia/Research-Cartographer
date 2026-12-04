/**
 * A concurrency limiter: at most `max` tasks run at once, the rest wait in order. Used to load
 * a landscape's paper details a few at a time (R4 decision R4-4: client batching, no new
 * endpoint), so 40 requests never leave the browser together.
 */
export type Limiter = <T>(task: () => Promise<T>) => Promise<T>;

export function createLimiter(max: number): Limiter {
  if (!Number.isInteger(max) || max < 1) throw new Error("a limiter needs max >= 1");
  let running = 0;
  const waiting: (() => void)[] = [];

  // A freed slot passes straight to the next waiter (the count does not drop), so a caller that
  // arrives before that waiter resumes cannot take the slot as well.
  const release = () => {
    const next = waiting.shift();
    if (next === undefined) running -= 1;
    else next();
  };

  return async <T>(task: () => Promise<T>): Promise<T> => {
    if (running >= max) {
      await new Promise<void>((resolve) => {
        waiting.push(resolve);
      });
    } else {
      running += 1;
    }
    try {
      return await task();
    } finally {
      release();
    }
  };
}

/** Requests in flight for paper details, across the whole app. */
export const PAPER_DETAIL_CONCURRENCY = 6;
export const paperDetailLimit: Limiter = createLimiter(PAPER_DETAIL_CONCURRENCY);
