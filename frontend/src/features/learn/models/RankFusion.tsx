import { useId, useState } from "react";
import { LabelTag } from "../../../design/ContentBlock";
import { Button } from "../../../design/primitives";
import { FLIP_K, KEYWORD, MEANING } from "./data";
import { fuse } from "./rrf";

const DEFAULT_K = 60;
const OPTIONS = ["Page A", "Page B", "They tie"] as const;
const ANSWER = 1;

function verdict(k: number): string {
  if (k === FLIP_K) return `At k = ${String(FLIP_K)}, pages A and B tie exactly.`;
  return k < FLIP_K
    ? "Page A comes before page B: with a small k, one list's first place is worth a lot."
    : "Page B comes before page A: with a larger k, first place is worth barely more than third, so agreement between the lists wins.";
}

/**
 * The "rank-fusion" model (L1): predict first, then move k and watch the merged order. The pages
 * and their ranks are made up; the arithmetic is reciprocal rank fusion, the same rule the
 * course uses for its try-it lists.
 */
export function RankFusion() {
  const id = useId();
  const [picked, setPicked] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const [k, setK] = useState(DEFAULT_K);
  const fused = fuse([KEYWORD, MEANING], k);
  const top = fused[0]?.score ?? 1;
  const a = 1 / (k + 1) + 1 / (k + 6);
  const b = 2 / (k + 3);

  return (
    <section aria-labelledby={`${id}-h`} className="grid gap-3">
      <h4 id={`${id}-h`} className="text-[24px] leading-tight font-normal">
        Try the merge
      </h4>
      <p className="flex flex-wrap gap-1.5">
        <LabelTag kind="general" />
        <LabelTag kind="example" />
      </p>
      <p className="max-w-[66ch] font-reading text-[18px] leading-relaxed">
        Reciprocal rank fusion gives each page{" "}
        <code className="rounded-mark bg-tone-2 px-1.5 font-mono text-[0.85em]">
          1 / (k + rank)
        </code>{" "}
        from every list it appears in, and adds them up. Only ranks count, never the raw scores.
      </p>

      <fieldset className="m-0 grid max-w-xl gap-2 border-0 p-0">
        <legend className="mb-2 font-medium">
          Predict first. Page A is 1st by keyword but 6th by meaning. Page B is 3rd in both. With k
          = 60, which comes first after merging?
        </legend>
        {OPTIONS.map((option, i) => {
          const state =
            picked === null
              ? undefined
              : i === ANSWER
                ? "right"
                : i === picked
                  ? "wrong"
                  : undefined;
          return (
            <button
              key={option}
              type="button"
              disabled={picked !== null}
              aria-pressed={picked === i}
              data-state={state}
              onClick={() => {
                setPicked(i);
                setOpen(true);
              }}
              className="flex cursor-pointer items-baseline gap-2.5 rounded-control border border-line bg-surface px-3.5 py-2.5 text-left hover:border-muted disabled:cursor-default data-[state=right]:border-ok data-[state=wrong]:border-bad"
            >
              <span aria-hidden="true" className="font-mono text-[13px] text-muted">
                {String.fromCharCode(65 + i)}
              </span>
              {option}
            </button>
          );
        })}
      </fieldset>
      <div role="status" className="text-[15px]">
        {picked !== null && (
          <p>
            <span className={picked === ANSWER ? "font-medium text-ok" : "font-medium text-bad"}>
              {picked === ANSWER ? "Right. " : "Not quite. "}
            </span>
            At k = 60, page B scores 2/63 ≈ 0.0317 and page A scores 1/61 + 1/66 ≈ 0.0315. Close,
            but agreement wins. Move k below {FLIP_K} and page A takes over.
          </p>
        )}
      </div>
      {!open && (
        <p>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setOpen(true);
            }}
          >
            Show the model without answering
          </Button>
        </p>
      )}

      {open && (
        <div className="grid gap-4 rounded-card border border-line-2 bg-surface p-4 sm:p-5">
          <div className="grid gap-4 sm:grid-cols-2">
            {(
              [
                ["Keyword ranks", KEYWORD, "bg-first"],
                ["Meaning ranks", MEANING, "bg-second"],
              ] as const
            ).map(([name, list, dot]) => (
              <div key={name} className="grid gap-2">
                <p className="flex items-center gap-2 text-[14px] font-medium">
                  <span aria-hidden="true" className={`size-2.5 rounded-full ${dot}`} />
                  {name}
                </p>
                <ol aria-label={name} className="flex flex-wrap gap-1.5">
                  {list.map((page, i) => (
                    <li
                      key={page}
                      className={`rounded-control border px-2 py-1 font-mono text-[13px] ${
                        page === "A" || page === "B" ? "border-accent text-accent" : "border-line-2"
                      }`}
                    >
                      {i + 1}. {page}
                    </li>
                  ))}
                </ol>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1">
            <label htmlFor={`${id}-k`} className="min-w-16 font-mono text-[14px]">
              k = {k}
            </label>
            <input
              id={`${id}-k`}
              type="range"
              min={1}
              max={100}
              step={1}
              value={k}
              onChange={(event) => {
                setK(Number(event.target.value));
              }}
              className="w-full accent-accent"
            />
            <span
              aria-hidden="true"
              className="col-start-2 flex justify-between font-mono text-[13px] text-muted"
            >
              <span>1</span>
              <span>100</span>
            </span>
          </div>

          <div className="grid gap-2">
            <p className="text-[14px] font-medium">Merged list</p>
            <ol aria-label="Merged list" className="grid gap-1.5">
              {fused.map((f, i) => (
                <li
                  key={f.id}
                  className="grid grid-cols-[1.25rem_4rem_minmax(0,1fr)_4.5rem] items-center gap-2.5 text-[14px]"
                >
                  <span className="font-mono text-[13px] text-muted">{i + 1}</span>
                  <span
                    className={`font-medium ${f.id === "A" || f.id === "B" ? "text-accent" : ""}`}
                  >
                    Page {f.id}
                  </span>
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 100 10"
                    preserveAspectRatio="none"
                    className="h-3.5 w-full rounded-mark bg-bg"
                  >
                    <rect
                      x={0}
                      y={0}
                      height={10}
                      width={(100 * (f.parts[0] ?? 0)) / top}
                      className="fill-first"
                    />
                    <rect
                      x={(100 * (f.parts[0] ?? 0)) / top}
                      y={0}
                      height={10}
                      width={(100 * (f.parts[1] ?? 0)) / top}
                      className="fill-second"
                    />
                  </svg>
                  <span className="text-right font-mono text-[13px] text-muted">
                    {f.score.toFixed(4)}
                  </span>
                </li>
              ))}
            </ol>
            <p className="text-[13px] text-muted">
              Bar colours: the keyword list&rsquo;s share, then the meaning list&rsquo;s.
            </p>
          </div>

          <p aria-live="polite" className="font-reading text-[17px] leading-relaxed">
            {verdict(k)}
          </p>
          <p className="font-mono text-[13px] text-muted">
            A: 1/{k + 1} + 1/{k + 6} = {a.toFixed(4)} · B: 1/{k + 3} + 1/{k + 3} = {b.toFixed(4)}
          </p>
        </div>
      )}
    </section>
  );
}
