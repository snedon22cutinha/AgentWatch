import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { authApi } from "@/api/auth";
import { setUnauthorizedHandler } from "@/api/client";
import { queryKeys } from "@/api/queryKeys";
import { tokenStorage } from "@/lib/tokenStorage";
import type { LoginRequest, RegisterRequest, User } from "@/types/auth";

import { AuthContext, type AuthContextValue, type AuthStatus } from "./AuthContext";

/**
 * Owns the session: the access token (via tokenStorage) and the current user (GET /auth/me).
 * Any 401 on an authenticated request clears the token, which drops the user back to anonymous.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(() => tokenStorage.get());

  // Keep state in sync with the store (this tab and other tabs).
  useEffect(() => tokenStorage.subscribe(setToken), []);

  // Expire the session client-side when the token's lifetime runs out.
  useEffect(() => {
    if (!token) return;
    const expiresAt = tokenStorage.expiresAt();
    if (expiresAt === null) return;
    const delay = Math.max(0, expiresAt - Date.now());
    // setTimeout overflows above ~24.8 days; tokens are far shorter.
    const timer = setTimeout(() => tokenStorage.clear(), Math.min(delay, 2_147_483_647));
    return () => clearTimeout(timer);
  }, [token]);

  const clearSession = useCallback(() => {
    tokenStorage.clear();
    setToken(null);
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
    enabled: token !== null,
    staleTime: 5 * 60_000,
  });

  const login = useCallback(
    async (credentials: LoginRequest): Promise<User> => {
      const tokenResponse = await authApi.login(credentials);
      queryClient.clear();
      tokenStorage.set(tokenResponse.access_token, tokenResponse.expires_in);
      setToken(tokenResponse.access_token);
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

  let status: AuthStatus;
  if (token === null) status = "anonymous";
  else if (meQuery.data) status = "authenticated";
  // A 401 already cleared the token above; anything else (network, 5xx) keeps the session.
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
      logout: clearSession,
    }),
    [status, meQuery, login, register, clearSession],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
