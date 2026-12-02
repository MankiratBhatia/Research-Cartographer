import { useQuery } from "@tanstack/react-query";
import { Command } from "cmdk";
import { useLocation, useMatch, useNavigate } from "react-router";
import { topicsQuery } from "../api/queries";
import { Modal } from "../components/ui/Modal";
import { LENS_INFO } from "../features/workspace/lenses";
import {
  DEFAULT_LENS,
  EMPTY_PARAMS,
  isValidSlug,
  parseLens,
  parseParams,
  workspaceHref,
} from "../features/workspace/workspaceUrl";

const ITEM =
  "flex cursor-pointer items-center justify-between gap-3 rounded-control px-3 py-2 text-sm text-ink aria-selected:bg-surface-2";
const HEADING =
  "[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:font-display [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:tracking-[0.1em] [&_[cmdk-group-heading]]:text-muted [&_[cmdk-group-heading]]:uppercase";

/**
 * Jump-to palette (Ctrl or Cmd + K). Lists the open workspace's lenses, the stored landscapes
 * and the two pages. Papers and concepts join it with the lenses. Only navigates: it runs no
 * command that changes anything.
 */
export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const match = useMatch("/l/:slug/:lens?");
  const slug = match?.params.slug;
  const inWorkspace = isValidSlug(slug) && parseLens(match?.params.lens) !== null ? slug : null;
  const topics = useQuery({ ...topicsQuery(), enabled: open });

  function go(to: string) {
    onOpenChange(false);
    void navigate(to);
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        onOpenChange(false);
      }}
      label="Jump to"
      placement="top"
    >
      <Command label="Jump to">
        <Command.Input
          data-autofocus
          placeholder="Jump to a lens, landscape or page"
          className="w-full border-b border-line bg-transparent px-4 py-3 text-[15px] text-ink outline-none placeholder:text-muted focus-visible:outline-none"
        />
        <Command.List className="max-h-[50dvh] overflow-y-auto p-1.5">
          <Command.Empty className="px-3 py-6 text-center text-sm text-muted">
            Nothing matches.
          </Command.Empty>
          {inWorkspace !== null && (
            <Command.Group heading="Lenses" className={HEADING}>
              {LENS_INFO.map(({ id, label }) => (
                <Command.Item
                  key={id}
                  value={`lens ${label}`}
                  className={ITEM}
                  onSelect={() => {
                    go(workspaceHref(inWorkspace, id, parseParams(location.search)));
                  }}
                >
                  {label}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          <Command.Group heading="Landscapes" className={HEADING}>
            {topics.isError && (
              <p role="alert" className="px-3 py-2 text-sm text-muted">
                The stored landscapes could not be loaded.
              </p>
            )}
            {topics.isPending && open && (
              <p role="status" className="px-3 py-2 text-sm text-muted">
                Loading landscapes…
              </p>
            )}
            {topics.data
              ?.filter((t) => isValidSlug(t.slug))
              .map((t) => (
                <Command.Item
                  key={t.slug}
                  value={`landscape ${t.topic} ${t.slug}`}
                  className={ITEM}
                  onSelect={() => {
                    go(workspaceHref(t.slug, DEFAULT_LENS, EMPTY_PARAMS));
                  }}
                >
                  <span>{t.topic}</span>
                  <span className="font-mono text-[12px] text-muted">{t.paper_count} papers</span>
                </Command.Item>
              ))}
          </Command.Group>
          <Command.Group heading="Pages" className={HEADING}>
            <Command.Item
              value="page Atlas home"
              className={ITEM}
              onSelect={() => {
                go("/");
              }}
            >
              Atlas
            </Command.Item>
            <Command.Item
              value="page Status"
              className={ITEM}
              onSelect={() => {
                go("/status");
              }}
            >
              Status
            </Command.Item>
          </Command.Group>
        </Command.List>
      </Command>
    </Modal>
  );
}
