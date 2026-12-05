import type { HealthResponse } from "../../api/types";
import { Modal } from "../../components/ui/Modal";
import { Button } from "../../design/primitives";

/**
 * Asked before every request that could start a build (R5.3, the owner's decision): even when
 * `/api/health` says builds are paused, because the operator may enable them between that
 * answer and the request. It states what a build is; it gives no cost figure, because the API
 * publishes none. While paused it also gives the API's own sentence for the pause.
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
  const paused = health !== undefined && !health.generation.available;
  return (
    <Modal open={topic !== null} onClose={onClose} label="Build a new landscape" placement="top">
      <div className="grid gap-3 p-5">
        <h2 className="font-display text-xl font-semibold">Build a new landscape?</h2>
        <p>
          NOVARA has no stored landscape for <strong>{topic}</strong>, as far as this page can tell.
          If the server has none either, it will build one.
        </p>
        {paused && (
          <p className="rounded-control border border-warn/30 bg-warn-soft px-3 py-2 text-sm">
            {health.generation.detail ??
              health.generation.title ??
              "New landscapes are not being built right now."}{" "}
            If that is still so when you confirm, the server refuses and nothing is built.
          </p>
        )}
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
          <Button data-autofocus onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={onConfirm}>
            Build landscape
          </Button>
        </div>
      </div>
    </Modal>
  );
}
