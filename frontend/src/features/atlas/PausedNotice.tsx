import { Link } from "react-router";

/**
 * The server refused to start a build (503 NEW_JOBS_DISABLED or WORKER_UNAVAILABLE). The title
 * and detail are the API's own fixed sentences, shown as supplied.
 */
export function PausedNotice({ title, detail }: { title: string | null; detail: string | null }) {
  return (
    <section
      role="status"
      aria-label="New builds are paused"
      className="grid gap-1.5 rounded-card border border-warn/30 bg-warn-soft px-4 py-3 text-sm"
    >
      {title !== null && <p className="font-semibold">{title}</p>}
      <p>{detail ?? "New landscapes are not being built right now."}</p>
      <p className="text-muted">
        The landscapes already stored can still be opened below, and their courses read.{" "}
        <Link to="/status" className="underline">
          What this means
        </Link>
      </p>
    </section>
  );
}
