/**
 * Only allow in-app redirect targets after login: a single leading "/" path. Rejects absolute
 * URLs, protocol-relative ("//evil"), backslash tricks ("/\evil") and control characters, so a
 * crafted ?next= / location state can't send the user to another site.
 */
export function safeRedirectPath(target: unknown, fallback = "/"): string {
  if (typeof target !== "string" || target.length === 0 || target.length > 2048) return fallback;
  if (!target.startsWith("/")) return fallback;
  if (target.startsWith("//") || target.startsWith("/\\")) return fallback;
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f\\]/.test(target)) return fallback;
  return target;
}
