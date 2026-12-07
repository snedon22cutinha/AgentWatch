import { NavLink } from "react-router";

import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { cn } from "@/lib/cn";

import { NAV_GROUPS } from "./navigation";

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const search = useGlobalSearch();
  return (
    <nav aria-label="Main" className="flex flex-1 flex-col px-2 py-2">
      {NAV_GROUPS.map((group) => (
        <ul
          key={group[0].to}
          className="border-t border-ink-700 py-2 first:border-t-0 last:mt-auto last:border-t"
        >
          {group.map((item) => (
            <li key={item.to}>
              <NavLink
                to={{ pathname: item.to, search }}
                end={"end" in item ? item.end : false}
                onClick={onNavigate}
                className={({ isActive }) =>
                  cn(
                    "block rounded-md px-3 py-1.5 text-sm",
                    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-white",
                    isActive
                      ? "bg-ink-50 font-medium text-ink-900"
                      : "text-ink-300 hover:bg-ink-800 hover:text-white",
                  )
                }
              >
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      ))}
    </nav>
  );
}
