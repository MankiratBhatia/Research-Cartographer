import { Link } from "react-router";
import { PageContainer } from "../../components/ui/PageContainer";

/** A well-formed address for a landscape that is not stored. Fixed sentences only. */
export function LandscapeNotFound() {
  return (
    <PageContainer>
      <section className="grid max-w-xl gap-3" aria-labelledby="landscape-missing">
        <h1 id="landscape-missing" className="text-2xl font-semibold">
          No stored landscape matches this address
        </h1>
        <p className="text-muted">
          The topic may not have been built, or the address may be mistyped. Builds of new topics
          may be paused; the status page says whether they are.
        </p>
        <p className="flex gap-4">
          <Link to="/">See the stored landscapes</Link>
          <Link to="/status">Status</Link>
        </p>
      </section>
    </PageContainer>
  );
}
