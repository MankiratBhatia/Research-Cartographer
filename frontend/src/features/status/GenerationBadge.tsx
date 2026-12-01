import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { healthQuery } from "../../api/queries";
import { generationBadge, TONE_CLASSES } from "./generationBadge";

/** The app bar's build-state pill; it links to the Status page that explains it. */
export function GenerationBadge() {
  const health = useQuery(healthQuery());
  const info = generationBadge(health.isError ? undefined : health.data, health.isError);
  return (
    <Link
      to="/status"
      data-badge={info.kind}
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12.5px] font-medium whitespace-nowrap no-underline ${TONE_CLASSES[info.tone]}`}
    >
      <span aria-hidden="true" className="size-[7px] rounded-full bg-current" />
      {info.label}
    </Link>
  );
}
