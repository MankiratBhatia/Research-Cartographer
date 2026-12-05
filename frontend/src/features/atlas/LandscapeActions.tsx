import { GraduationCap, Network, Route } from "lucide-react";
import { Link } from "react-router";
import { buttonClass, type ButtonSize } from "../../design/classes";
import { EMPTY_PARAMS, workspaceHref } from "../workspace/workspaceUrl";

/**
 * A landscape's three ways in, in the learning order of R4 section 1: Start learning (the
 * course; "Continue learning" once this browser has marked a lesson done), Tour the field, Open
 * the map. Each link names its landscape for assistive technology, since a page lists several.
 */
export function LandscapeActions({
  slug,
  topic,
  lessonsDone,
  size = "md",
}: {
  slug: string;
  topic: string;
  lessonsDone: number;
  size?: ButtonSize;
}) {
  const icon = size === "sm" ? 13 : 15;
  return (
    <span className="flex flex-wrap gap-2">
      <Link
        to={workspaceHref(slug, "learn", EMPTY_PARAMS)}
        className={buttonClass("primary", size)}
      >
        <GraduationCap size={icon} aria-hidden="true" />
        {lessonsDone > 0 ? "Continue learning" : "Start learning"}
        <span className="sr-only">: {topic}</span>
      </Link>
      <Link
        to={workspaceHref(slug, "tour", EMPTY_PARAMS)}
        className={buttonClass("secondary", size)}
      >
        <Route size={icon} aria-hidden="true" />
        Tour the field
        <span className="sr-only">: {topic}</span>
      </Link>
      <Link
        to={workspaceHref(slug, "map", EMPTY_PARAMS)}
        className={buttonClass("secondary", size)}
      >
        <Network size={icon} aria-hidden="true" />
        Open the map
        <span className="sr-only">: {topic}</span>
      </Link>
    </span>
  );
}
