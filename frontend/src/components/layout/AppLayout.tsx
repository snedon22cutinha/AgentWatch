import { useState } from "react";
import { Link, Outlet } from "react-router";

import { ProjectSwitcher } from "./ProjectSwitcher";
import { Sidebar } from "./Sidebar";
import { TimeRangePicker } from "./TimeRangePicker";
import { UserMenu } from "./UserMenu";

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2 font-semibold text-slate-900">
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
      <aside className="hidden border-r border-slate-200 bg-white lg:block">
        <div className="flex h-14 items-center border-b border-slate-200 px-4">
          <Logo />
        </div>
        <Sidebar />
      </aside>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-slate-200 bg-white px-4">
          <button
            type="button"
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden"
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
          <div className="flex flex-1 flex-wrap items-center justify-end gap-3">
            <ProjectSwitcher />
            <TimeRangePicker />
            <UserMenu />
          </div>
        </header>
        {mobileNavOpen ? (
          <div className="border-b border-slate-200 bg-white lg:hidden">
            <Sidebar onNavigate={() => setMobileNavOpen(false)} />
          </div>
        ) : null}
        <main className="flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
