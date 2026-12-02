import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { topicsQuery } from "../../api/queries";
import { NotFound } from "../../app/pages/NotFound";
import { Failure } from "../../components/ui/Failure";
import { PageContainer } from "../../components/ui/PageContainer";
import { useDocumentTitle } from "../../components/ui/useDocumentTitle";
import { LandscapeNotFound } from "./LandscapeNotFound";
import { lensLabel } from "./lenses";
import { WorkspaceLayout } from "./WorkspaceLayout";
import { isValidSlug, parseLens } from "./workspaceUrl";

/** `/l/:slug/:lens?`. Validates the address, then finds the landscape among the stored ones. */
export function Workspace() {
  const { slug, lens: segment } = useParams();
  const lens = parseLens(segment);
  const valid = isValidSlug(slug) && lens !== null;
  const topics = useQuery({ ...topicsQuery(), enabled: valid });
  const topic = valid ? topics.data?.find((t) => t.slug === slug) : undefined;
  useDocumentTitle(topic ? `${topic.topic} · ${lensLabel(lens ?? "overview")}` : null);

  // An unknown lens or a malformed slug is a mistyped address, and nothing is looked up.
  if (!valid) return <NotFound />;
  if (topics.isPending) {
    return (
      <PageContainer>
        <p role="status" className="text-muted">
          Loading the landscape…
        </p>
      </PageContainer>
    );
  }
  if (topics.isError) {
    return (
      <PageContainer>
        <Failure error={topics.error} onRetry={() => void topics.refetch()} />
      </PageContainer>
    );
  }
  if (topic === undefined) return <LandscapeNotFound />;
  return <WorkspaceLayout slug={slug} lens={lens} topic={topic} />;
}
