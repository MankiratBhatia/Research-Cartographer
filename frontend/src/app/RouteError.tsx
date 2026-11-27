import { Link, isRouteErrorResponse, useRouteError } from "react-router";
import { Wordmark } from "../components/Logo";

/**
 * Last-resort boundary for errors thrown while rendering a route. It never shows the error's
 * own text (which could carry anything): only a fixed sentence and a way back.
 */
export function RouteError() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  return (
    <div className="mx-auto grid max-w-xl gap-4 px-4 py-16">
      <Wordmark />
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
            onClick={() => window.location.reload()}
          >
            Reload
          </button>
        )}
      </p>
    </div>
  );
}
