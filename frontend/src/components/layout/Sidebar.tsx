import { NavLink } from "react-router";

import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { cn } from "@/lib/cn";

import { NAV_ITEMS } from "./navigation";

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const search = useGlobalSearch();
  return (
    <nav aria-label="Main" className="flex flex-col gap-1 p-3">
      {NAV_ITEMS.map((item) => (
        <NavLink
          key={item.to}
          to={{ pathname: item.to, search }}
          end={"end" in item ? item.end : false}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "rounded-md px-3 py-2 text-sm font-medium",
              isActive
                ? "bg-indigo-50 text-indigo-700"
                : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
            )
          }
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}
