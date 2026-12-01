import { Component, type ErrorInfo, type ReactNode } from "react";

/**
 * Outermost boundary, around the router itself: it catches what the route boundary cannot (a
 * failure in the router or providers). It sits outside the router, so it offers a plain link
 * rather than a router one, and it shows fixed sentences only. The error is logged by the
 * browser console and never put on the page.
 */
export class GlobalErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo): void {
    console.error("NOVARA render error", error, info.componentStack);
  }

  override render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="mx-auto grid max-w-xl gap-4 px-4 py-16">
        <h1 className="text-2xl font-semibold">Something went wrong</h1>
        <p className="text-muted">
          NOVARA hit an unexpected problem and could not show this page. Reloading usually fixes it.
        </p>
        <p className="flex gap-4">
          <a href="/">Go to the start page</a>
        </p>
      </div>
    );
  }
}
