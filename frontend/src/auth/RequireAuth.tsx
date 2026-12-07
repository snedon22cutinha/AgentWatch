import { Navigate, Outlet, useLocation } from "react-router";

import { ErrorState } from "@/components/ui/ErrorState";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { safeRedirectPath } from "@/lib/redirect";

import { useAuth } from "./useAuth";

export interface LoginLocationState {
  from?: string;
}

/** Route guard: renders child routes only for a signed-in user. */
export function RequireAuth() {
  const { status, error, retry } = useAuth();
  const location = useLocation();

  if (status === "loading") return <FullPageSpinner label="Checking your session…" />;
  if (status === "error") {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <ErrorState title="Couldn't load your account" error={error} onRetry={retry} />
      </div>
    );
  }
  if (status === "anonymous") {
    const state: LoginLocationState = { from: `${location.pathname}${location.search}` };
    return <Navigate to="/login" replace state={state} />;
  }
  return <Outlet />;
}

/**
 * Inverse guard for /login and /register: once signed in, go back to the page that sent the
 * user here (validated in-app path only) or to the home page.
 */
export function RedirectIfAuthenticated() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "authenticated") {
    const from = (location.state as LoginLocationState | null)?.from;
    return <Navigate to={safeRedirectPath(from)} replace />;
  }
  return <Outlet />;
}
