import { Link } from "react-router";

export function NotFound() {
  return (
    <section className="grid max-w-xl gap-3" aria-labelledby="not-found-title">
      <h1 id="not-found-title" className="text-2xl font-semibold">
        This page doesn't exist
      </h1>
      <p className="text-muted">The address may be mistyped, or the page may have moved.</p>
      <p>
        <Link to="/">Go to the start page</Link>
      </p>
    </section>
  );
}
