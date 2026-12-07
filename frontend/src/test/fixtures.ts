import type { User } from "@/types/auth";
import type { Page } from "@/types/api";
import type { Project } from "@/types/project";

export const testUser: User = {
  id: "11111111-1111-1111-1111-111111111111",
  email: "ada@example.com",
  full_name: "Ada Lovelace",
  is_active: true,
  created_at: "2026-12-01T10:00:00Z",
};

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: "22222222-2222-2222-2222-222222222222",
    name: "Support bot",
    description: null,
    is_demo: false,
    retention_days: null,
    role: "owner",
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function page<T>(items: T[]): Page<T> {
  return { items, total: items.length, limit: 100, offset: 0 };
}
