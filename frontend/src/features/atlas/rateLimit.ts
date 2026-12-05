/**
 * The wait after a 429, kept in memory at module level so it survives in-app navigation (the
 * Atlas unmounts when a person opens a landscape and comes back). A reload loses it, which is
 * acceptable: the server still refuses. Nothing here is written to any browser store.
 */
export interface RateBlock {
  /** `Date.now()` value at which the wait ends. */
  until: number;
  /** Whole seconds left when this value was made (for the notice; not live). */
  seconds: number;
  /** The API's own sentence for the 429. */
  detail: string | null;
}

/** Used when a 429 carries no readable `Retry-After`. */
export const FALLBACK_BLOCK_SECONDS = 60;
/**
 * The longest wait honoured. The API's build limits are per hour, so a longer `Retry-After`
 * (a misconfigured proxy, a hostile response) is cut to an hour instead of switching the action
 * off for days; the server still refuses if it is asked too early.
 */
export const MAX_BLOCK_SECONDS = 3600;

let block: RateBlock | null = null;

export function blockMapping(seconds: number | null, detail: string | null): RateBlock {
  const wait =
    seconds === null || !Number.isFinite(seconds)
      ? FALLBACK_BLOCK_SECONDS
      : Math.min(Math.max(Math.ceil(seconds), 1), MAX_BLOCK_SECONDS);
  block = { until: Date.now() + wait * 1000, seconds: wait, detail };
  return block;
}

/** The wait still in force, or null (an ended wait is dropped). */
export function currentBlock(): RateBlock | null {
  if (block !== null && block.until <= Date.now()) block = null;
  return block === null
    ? null
    : { ...block, seconds: Math.max(1, Math.ceil((block.until - Date.now()) / 1000)) };
}

export function clearBlock(): void {
  block = null;
}
