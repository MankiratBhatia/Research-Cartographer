import { useCallback, useMemo } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import {
  DEFAULT_LENS,
  buildSearch,
  parseLens,
  parseParams,
  selectionOf,
  withSelection,
  workspaceHref,
  type Lens,
  type Selection,
  type WorkspaceParams,
} from "./workspaceUrl";

/** Marks a history entry that opened the Inspector, so Back (or Close) can undo exactly that. */
interface InspectorState {
  inspector: true;
  /** The non-selection parameters (`?v=…&year=…`) at the moment the Inspector opened. */
  base: string;
}

function openedInspector(state: unknown): InspectorState | null {
  if (typeof state !== "object" || state === null) return null;
  const s = state as Partial<InspectorState>;
  return s.inspector === true && typeof s.base === "string" ? (s as InspectorState) : null;
}

/**
 * The one typed reader and writer of workspace view state. Reads the lens and parameters from
 * the URL (validated: bad values are dropped); every change goes back through the URL.
 *
 * History: opening the Inspector pushes an entry, so Back closes it; switching what the open
 * Inspector shows, and every filter change, replaces the entry. Closing returns to the entry
 * that opened it, but only when nothing else changed since: if a filter or the version changed
 * while it was open, closing clears the selection in place so those changes are kept. A link
 * that arrived already open also clears in place.
 */
export function useWorkspaceView(slug: string) {
  const { lens: segment } = useParams();
  const location = useLocation();
  const navigate = useNavigate();

  const lens: Lens | null = parseLens(segment);
  const params = useMemo(() => parseParams(location.search), [location.search]);
  const selection = selectionOf(params);
  const opened = openedInspector(location.state);

  const href = useCallback(
    (patch: Partial<WorkspaceParams> = {}, nextLens: Lens = lens ?? DEFAULT_LENS) =>
      workspaceHref(slug, nextLens, { ...params, ...patch }),
    [slug, lens, params],
  );

  /** Change filters (version, year) without adding a history entry. */
  const setParams = useCallback(
    (patch: Partial<WorkspaceParams>) => {
      void navigate(href(patch), { replace: true, state: location.state as unknown });
    },
    [href, navigate, location.state],
  );

  /** Show `next` in the Inspector. The first selection pushes an entry; later ones replace it. */
  const select = useCallback(
    (next: Selection) => {
      const nextParams = withSelection(params, next);
      const url = workspaceHref(slug, lens ?? DEFAULT_LENS, nextParams);
      if (selection === null) {
        const state: InspectorState = {
          inspector: true,
          base: buildSearch(withSelection(params, null)),
        };
        void navigate(url, { state });
      } else {
        void navigate(url, { replace: true, state: location.state as unknown });
      }
    },
    [slug, lens, params, selection, navigate, location.state],
  );

  const closeInspector = useCallback(() => {
    if (selection === null) return;
    const cleared = withSelection(params, null);
    if (opened !== null && opened.base === buildSearch(cleared)) {
      void navigate(-1);
    } else {
      void navigate(workspaceHref(slug, lens ?? DEFAULT_LENS, cleared), { replace: true });
    }
  }, [selection, opened, navigate, slug, lens, params]);

  return { lens, params, selection, href, setParams, select, closeInspector };
}
