import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { authApi } from "@/api/auth";
import { setUnauthorizedHandler } from "@/api/client";
import { queryKeys } from "@/api/queryKeys";
import { tokenStorage } from "@/lib/tokenStorage";
import type { LoginRequest, RegisterRequest, User } from "@/types/auth";

import { AuthContext, type AuthContextValue, type AuthStatus } from "./AuthContext";

/**
 * Owns the session and the current user (GET /auth/me). The API client refreshes access tokens;
 * when the session can no longer be refreshed the user drops back to anonymous.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [signedIn, setSignedIn] = useState(() => tokenStorage.hasSession());

  // Keep state in sync with the store (this tab and other tabs).
  useEffect(() => tokenStorage.subscribe(setSignedIn), []);

  const clearSession = useCallback(() => {
    tokenStorage.clear();
    setSignedIn(false);
    // Drop every cached response that belonged to the previous user.
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    setUnauthorizedHandler(clearSession);
    return () => setUnauthorizedHandler(null);
  }, [clearSession]);

  const meQuery = useQuery({
    queryKey: queryKeys.auth.me,
    queryFn: ({ signal }) => authApi.me(signal),
    enabled: signedIn,
    staleTime: 5 * 60_000,
  });

  const login = useCallback(
    async (credentials: LoginRequest): Promise<User> => {
      const tokenResponse = await authApi.login(credentials);
      queryClient.clear();
      tokenStorage.set(tokenResponse.access_token, tokenResponse.expires_in);
      setSignedIn(true);
      const user = await queryClient.query({
        queryKey: queryKeys.auth.me,
        queryFn: ({ signal }) => authApi.me(signal),
        staleTime: 5 * 60_000,
      });
      return user;
    },
    [queryClient],
  );

  const register = useCallback(
    async (data: RegisterRequest): Promise<User> => {
      await authApi.register(data);
      return login({ email: data.email, password: data.password });
    },
    [login],
  );

  const logout = useCallback(() => {
    clearSession();
    // Revoke the refresh token server-side. Signing out here does not depend on it.
    authApi.logout().catch(() => undefined);
  }, [clearSession]);

  let status: AuthStatus;
  if (!signedIn) status = "anonymous";
  else if (meQuery.data) status = "authenticated";
  // A refused refresh already ended the session; anything else (network, 5xx) keeps the session.
  else if (meQuery.isError) status = "error";
  else status = "loading";

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user: status === "authenticated" ? (meQuery.data ?? null) : null,
      error: status === "error" ? meQuery.error : null,
      retry: () => void meQuery.refetch(),
      login,
      register,
      logout,
    }),
    [status, meQuery, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
