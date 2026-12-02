import { Link } from "react-router";
import { LENS_INFO } from "./lenses";
import type { Lens, WorkspaceParams } from "./workspaceUrl";

/**
 * Lens switcher: real links, so each lens is an address, middle-click and Back work, and Tab
 * reaches every one. Selection and filters carry across lenses. Scrolls sideways on a phone.
 */
export function LensTabs({
  current,
  hrefFor,
}: {
  current: Lens;
  hrefFor: (patch: Partial<WorkspaceParams>, lens: Lens) => string;
}) {
  return (
    <nav aria-label="Lenses" className="-mx-1 overflow-x-auto">
      <ul className="flex gap-0.5">
        {LENS_INFO.map(({ id, label, icon: Icon }) => {
          const active = id === current;
          return (
            <li key={id}>
              <Link
                to={hrefFor({}, id)}
                aria-current={active ? "page" : undefined}
                className={`inline-flex items-center gap-1.5 border-b-2 px-2.5 py-2.5 text-sm font-medium whitespace-nowrap no-underline ${
                  active ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"
                }`}
              >
                <Icon size={15} aria-hidden="true" />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
