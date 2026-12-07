import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="flex min-h-[50vh] flex-col items-center justify-center gap-3 text-center">
      <p className="text-sm font-semibold text-accent-600">404</p>
      <h1 className="text-xl font-semibold text-ink-900">Page not found</h1>
      <Link to="/" className="text-sm font-medium text-accent-600 hover:text-accent-500">
        Go to the dashboard
      </Link>
    </div>
  );
}
