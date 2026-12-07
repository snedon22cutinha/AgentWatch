import type { Page } from "@/types/api";
import type {
  ApiKey,
  ApiKeyCreated,
  Pricing,
  PricingCreate,
  RecalculateResult,
} from "@/types/settings";

import { apiRequest } from "./client";

const project = (id: string) => `/projects/${encodeURIComponent(id)}`;

export const apiKeysApi = {
  list: (projectId: string, query: { limit: number; offset: number }, signal?: AbortSignal) =>
    apiRequest<Page<ApiKey>>(`${project(projectId)}/api-keys`, { query, signal }),

  create: (projectId: string, name: string) =>
    apiRequest<ApiKeyCreated>(`${project(projectId)}/api-keys`, {
      method: "POST",
      body: { name },
    }),

  revoke: (projectId: string, keyId: string) =>
    apiRequest<ApiKey>(`${project(projectId)}/api-keys/${encodeURIComponent(keyId)}/revoke`, {
      method: "POST",
    }),
};

export const pricingApi = {
  list: (projectId: string, query: { limit: number; offset: number }, signal?: AbortSignal) =>
    apiRequest<Page<Pricing>>(`${project(projectId)}/pricing`, { query, signal }),

  create: (projectId: string, body: PricingCreate) =>
    apiRequest<Pricing>(`${project(projectId)}/pricing`, { method: "POST", body }),

  retire: (projectId: string, pricingId: string, effectiveTo: string) =>
    apiRequest<Pricing>(`${project(projectId)}/pricing/${encodeURIComponent(pricingId)}`, {
      method: "PATCH",
      body: { effective_to: effectiveTo },
    }),

  recalculate: (projectId: string) =>
    apiRequest<RecalculateResult>(`${project(projectId)}/pricing/recalculate`, {
      method: "POST",
    }),
};
