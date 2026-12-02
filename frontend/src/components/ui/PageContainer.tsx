import type { ReactNode } from "react";

/** The centred column for pages that are not the full-width workspace. */
export function PageContainer({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-6xl px-4 py-8">{children}</div>;
}
