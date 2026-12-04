import type { HealthResponse } from "../../api/types";
import { Modal } from "../../components/ui/Modal";

const BUTTON = "cursor-pointer rounded-control border px-3 py-1.5 text-sm";

/**
 * Asked before a request that could start a build (only when `/api/health` says builds are
 * available, or could not say). It states what a build is; it gives no cost figure, because the
 * API publishes none. A paused API cannot start one, so it is never asked then.
 */
export function ConfirmBuildDialog({
  topic,
  health,
  onConfirm,
  onClose,
}: {
  /** The trimmed topic to build, or null while closed. */
  topic: string | null;
  health: HealthResponse | undefined;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const replays = health?.generation.llm_replies === "fixtures";
  return (
    <Modal open={topic !== null} onClose={onClose} label="Build a new landscape" placement="top">
      <div className="grid gap-3 p-5">
        <h2 className="text-lg font-semibold">Build a new landscape?</h2>
        <p>
          NOVARA has no stored landscape for <strong>{topic}</strong>, as far as this page can tell.
          If the server has none either, it will build one.
        </p>
        {replays ? (
          <p className="text-muted">
            This server answers new builds from saved replies instead of calling a language model,
            so the text of the result is not live model output.
          </p>
        ) : (
          <p className="text-muted">
            A new landscape is built by a paid pipeline: it searches arXiv and asks a language model
            to extract claims and write text. The operator limits what one build may cost.
          </p>
        )}
        <p className="text-muted">
          A build runs in the background and you can follow it. If this request starts the build,
          you can cancel it from this tab while it runs; if it joins a build already running, only
          the request that started that one can.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <button
            type="button"
            data-autofocus
            onClick={onClose}
            className={`${BUTTON} border-line bg-surface text-ink`}
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className={`${BUTTON} border-accent bg-accent text-accent-ink`}
          >
            Build landscape
          </button>
        </div>
      </div>
    </Modal>
  );
}
