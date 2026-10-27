import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { EmptyState } from "@/components/ui/misc";
import { useTitle } from "@/lib/hooks";

/** Unknown URLs and render errors, outside the app shell so it works signed out too. */
export function RouteError() {
  const error = useRouteError();
  const notFound = isRouteErrorResponse(error) && error.status === 404;
  useTitle(notFound ? "Page not found" : "Something went wrong");
  return (
    <main className="mx-auto max-w-lg px-4 py-24">
      <EmptyState
        title={notFound ? "Page not found" : "Something went wrong"}
        action={
          <Link to="/overview" className="text-sm font-medium text-navy hover:underline">
            Go to overview
          </Link>
        }
      >
        {notFound ? "The link may be wrong, or the page has moved." : "Reload the page to try again."}
      </EmptyState>
    </main>
  );
}
