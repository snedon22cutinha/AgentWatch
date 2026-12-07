import { createContext } from "react";

import type { LoginRequest, RegisterRequest, User } from "@/types/auth";

/** "error": a token exists but the current user could not be loaded (not a 401). */
export type AuthStatus = "loading" | "authenticated" | "anonymous" | "error";

export interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  /** Why loading the current user failed (status "error"). */
  error: unknown;
  /** Retry loading the current user after an error. */
  retry: () => void;
  login: (credentials: LoginRequest) => Promise<User>;
  /** Creates the account, then signs in with the same credentials. */
  register: (data: RegisterRequest) => Promise<User>;
  logout: () => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);
