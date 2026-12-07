import { useState } from "react";
import { Link, Outlet } from "react-router";

import { ProjectSwitcher } from "./ProjectSwitcher";
import { Sidebar } from "./Sidebar";
import { TimeRangePicker } from "./TimeRangePicker";
import { UserMenu } from "./UserMenu";

function Logo({ className = "text-ink-900" }: { className?: string }) {
  return (
    <Link to="/" className={`flex items-center gap-2 font-semibold ${className}`}>
      <img src="/favicon.svg" alt="" className="h-6 w-6" />
      AgentWatch
    </Link>
  );
}

/** Authenticated shell: sidebar navigation, project switcher, time range, user menu. */
export function AppLayout() {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[14rem_1fr]">
      <aside className="hidden bg-ink-900 lg:block">
        {/* Stays in view while the page scrolls, so Settings remains at the foot. */}
        <div className="sticky top-0 flex h-screen flex-col overflow-y-auto">
          <div className="flex h-14 shrink-0 items-center px-5">
            <Logo className="text-white" />
          </div>
          <Sidebar />
        </div>
      </aside>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-10 flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 border-b border-ink-200 bg-white px-4 py-2">
          <button
            type="button"
            className="rounded-md p-1.5 text-ink-600 hover:bg-ink-100 lg:hidden"
            aria-label="Open navigation"
            aria-expanded={mobileNavOpen}
            onClick={() => setMobileNavOpen((v) => !v)}
          >
            <svg viewBox="0 0 20 20" className="h-5 w-5" fill="currentColor" aria-hidden="true">
              <path d="M3 5h14v2H3zM3 9h14v2H3zM3 13h14v2H3z" />
            </svg>
          </button>
          <div className="lg:hidden">
            <Logo />
          </div>
          <div className="flex w-full min-w-0 flex-wrap items-center justify-end gap-3 sm:w-auto sm:flex-1">
            <ProjectSwitcher />
            <TimeRangePicker />
            <UserMenu />
          </div>
        </header>
        {mobileNavOpen ? (
          <div className="bg-ink-900 lg:hidden">
            <Sidebar onNavigate={() => setMobileNavOpen(false)} />
          </div>
        ) : null}
        <main className="flex-1 px-4 py-5 sm:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
