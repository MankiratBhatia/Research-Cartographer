import type { ReactNode } from "react";
import { generatedOn } from "../../data/atlasModel";

/** "Version 2 · generated 23 Nov 2026" with a machine-readable date. */
export function VersionLine({ version, generatedAt }: { version: number; generatedAt: string }) {
  const date = generatedOn(generatedAt);
  return (
    <span>
      Version {version}
      {date !== null && (
        <>
          {" "}
          · generated <time dateTime={generatedAt}>{date}</time>
        </>
      )}
    </span>
  );
}

export interface ReadoutItem {
  label: string;
  value: ReactNode;
}

/** A row of figures, each a number over its label, as a description list. */
export function Readout({ items, small = false }: { items: ReadoutItem[]; small?: boolean }) {
  return (
    <dl className={`flex flex-wrap ${small ? "gap-x-5 gap-y-2" : "gap-x-7 gap-y-3"}`}>
      {items.map((item) => (
        <div key={item.label} className="grid">
          <dt className="order-2 text-[12px] text-muted">{item.label}</dt>
          <dd
            className={`order-1 m-0 font-mono font-medium text-ink tabular-nums ${
              small ? "text-[15px]" : "text-[22px] leading-tight"
            }`}
          >
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
