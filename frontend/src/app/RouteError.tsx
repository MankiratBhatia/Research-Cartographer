import { Link, isRouteErrorResponse, useRouteError } from "react-router";
import { Wordmark } from "../components/Logo";

/**
 * Boundary for errors thrown while loading or rendering a route. It never shows the error's own
 * text (which could carry anything): only fixed sentences and a way back home.
 *
 * `embedded` is the boundary inside the app shell (the bar stays); the default replaces the
 * whole page and is the last resort for a failure in the shell itself.
 */
export function RouteError({ embedded = false }: { embedded?: boolean }) {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  return (
    <div className={`mx-auto grid w-full max-w-xl gap-4 px-4 ${embedded ? "py-10" : "py-16"}`}>
      {!embedded && <Wordmark />}
      <h1 className="text-2xl font-semibold">
        {notFound ? "This page doesn't exist" : "Something went wrong"}
      </h1>
      <p className="text-muted">
        {notFound
          ? "The address may be mistyped, or the page may have moved."
          : "NOVARA hit an unexpected problem showing this page. Reloading usually fixes it."}
      </p>
      <p className="flex gap-4">
        <Link to="/">Go to the start page</Link>
        {!notFound && (
          <button
            type="button"
            className="cursor-pointer text-accent underline"
            onClick={() => {
              window.location.reload();
            }}
          >
            Reload
          </button>
        )}
      </p>
    </div>
  );
}
