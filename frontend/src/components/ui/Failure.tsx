import { userMessage } from "../../api/errors";

/** A failed request: the API's fixed sentence (or ours), and a way to try again. */
export function Failure({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="grid gap-2 rounded-card border border-bad/30 bg-bad-soft px-4 py-3 text-sm"
    >
      <p>{userMessage(error)}</p>
      <p>
        <button
          type="button"
          onClick={onRetry}
          className="cursor-pointer rounded-control border border-line bg-surface px-3 py-1 text-ink"
        >
          Try again
        </button>
      </p>
    </div>
  );
}
