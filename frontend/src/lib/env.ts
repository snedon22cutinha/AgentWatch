/**
 * Runtime configuration read from Vite env variables (VITE_* only; they are public).
 */

function normalizeBaseUrl(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (value === "") return "";
  // Strip trailing slashes and an accidental /api/v1 suffix: the client adds the prefix.
  return value.replace(/\/+$/, "").replace(/\/api\/v1$/, "");
}

export const env = {
  /** Backend origin, e.g. "http://localhost:8000". Empty string = same origin. */
  apiBaseUrl: normalizeBaseUrl(import.meta.env.VITE_API_BASE_URL),
} as const;

export { normalizeBaseUrl };
