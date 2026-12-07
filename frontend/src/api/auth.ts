import type { LoginRequest, RegisterRequest, TokenResponse, User } from "@/types/auth";

import { apiRequest } from "./client";

export const authApi = {
  login: (data: LoginRequest) =>
    apiRequest<TokenResponse>("/auth/login", {
      method: "POST",
      body: data,
      auth: false,
      cookies: true,
    }),

  logout: () =>
    apiRequest<undefined>("/auth/logout", { method: "POST", auth: false, cookies: true }),

  register: (data: RegisterRequest) =>
    apiRequest<User>("/auth/register", { method: "POST", body: data, auth: false }),

  me: (signal?: AbortSignal) => apiRequest<User>("/auth/me", { signal }),
};
