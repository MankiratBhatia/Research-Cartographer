import { Link } from "react-router";
import { LENS_INFO, STAGE_NAMES, STAGES } from "./lenses";
import type { Lens, WorkspaceParams } from "./workspaceUrl";

/**
 * The lens switcher, grouped by learning stage (Understand, Connect, Explore). Real links, so
 * each lens is an address, middle-click and Back work, and Tab reaches every one; the view state
 * travels with the lens. In the rail it is a column; on a phone the same list is one row that
 * scrolls sideways under the header (the stage names stay for screen readers).
 */
export function LensRail({
  current,
  hrefFor,
}: {
  current: Lens;
  hrefFor: (patch: Partial<WorkspaceParams>, lens: Lens) => string;
}) {
  return (
    <nav
      aria-label="Lenses"
      className="-mx-1 flex overflow-x-auto min-[720px]:mx-0 min-[720px]:grid min-[720px]:gap-3 min-[720px]:overflow-visible"
    >
      {STAGES.map((stage) => (
        <div key={stage} className="flex min-[720px]:grid min-[720px]:gap-0.5">
          <h2
            id={`stage-${stage}`}
            className="sr-only min-[720px]:not-sr-only min-[720px]:px-2 min-[720px]:pb-1 min-[720px]:text-[11px] min-[720px]:font-semibold min-[720px]:tracking-[0.08em] min-[720px]:text-muted min-[720px]:uppercase"
          >
            {STAGE_NAMES[stage]}
          </h2>
          <ul
            aria-labelledby={`stage-${stage}`}
            className="flex min-[720px]:grid min-[720px]:gap-0.5"
          >
            {LENS_INFO.filter((l) => l.stage === stage).map(({ id, label, icon: Icon }) => {
              const active = id === current;
              return (
                <li key={id}>
                  <Link
                    to={hrefFor({}, id)}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-2 border-b-2 px-2.5 py-2.5 text-sm font-medium whitespace-nowrap no-underline min-[720px]:rounded-control min-[720px]:border-b-0 min-[720px]:py-1.5 ${
                      active
                        ? "border-accent text-ink min-[720px]:bg-accent-soft"
                        : "border-transparent text-muted hover:text-ink min-[720px]:hover:bg-tone-2"
                    }`}
                  >
                    <Icon size={15} aria-hidden="true" className="flex-none" />
                    {label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}
