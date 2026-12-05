import { useId, useState } from "react";
import type { Check } from "../../api/types";
import { Button } from "../../design/primitives";

/**
 * A lesson's check question, from the curated primer (as the course notice says). Choosing an
 * option and checking it shows whether it was right and the primer's explanation. Nothing is
 * stored: the answer is the reader's own business.
 */
export function CheckQuestion({ check }: { check: Check }) {
  const id = useId();
  const [choice, setChoice] = useState<number | null>(null);
  const [checked, setChecked] = useState<number | null>(null);
  const answer = check.options[check.answer];
  const right = checked !== null && checked === check.answer;

  return (
    <section
      aria-labelledby={`${id}-title`}
      className="grid gap-3 rounded-card border border-line bg-surface p-4"
    >
      <div className="grid gap-0.5">
        <h4 id={`${id}-title`} className="font-body text-[16px] font-medium tracking-normal">
          Check your understanding
        </h4>
        <p className="text-[13px] text-muted">A question from the curated primer.</p>
      </div>
      <form
        className="grid gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (choice !== null) setChecked(choice);
        }}
      >
        <fieldset className="m-0 grid gap-2 border-0 p-0">
          <legend className="mb-2 font-medium text-ink">{check.question}</legend>
          {check.options.map((option, i) => (
            <label
              key={i}
              className="flex cursor-pointer items-start gap-2.5 rounded-control px-2 py-1.5 hover:bg-tone-2"
            >
              <input
                type="radio"
                name={`${id}-option`}
                value={i}
                checked={choice === i}
                onChange={() => {
                  setChoice(i);
                  setChecked(null);
                }}
                className="mt-1 accent-accent"
              />
              <span className="min-w-0 [overflow-wrap:anywhere]">{option}</span>
            </label>
          ))}
        </fieldset>
        <p>
          <Button type="submit" size="sm" disabled={choice === null}>
            Check answer
          </Button>
        </p>
      </form>
      <div role="status" className="grid gap-1 text-sm">
        {checked !== null && (
          <>
            <p className={right ? "font-medium text-ok" : "font-medium text-warn"}>
              {right ? "Right." : `Not quite. The answer is: ${answer ?? ""}`}
            </p>
            <p className="text-ink">{check.why}</p>
          </>
        )}
      </div>
    </section>
  );
}
