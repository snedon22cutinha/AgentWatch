import { useAuth } from "@/auth/useAuth";

import { Button } from "../ui/Button";

export function UserMenu() {
  const { user, logout } = useAuth();
  if (!user) return null;
  return (
    <div className="flex items-center gap-3">
      <span className="hidden text-sm text-slate-600 sm:inline" title={user.email}>
        {user.full_name ?? user.email}
      </span>
      <Button variant="ghost" size="sm" onClick={logout}>
        Sign out
      </Button>
    </div>
  );
}
