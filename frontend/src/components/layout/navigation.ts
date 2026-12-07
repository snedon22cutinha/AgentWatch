/**
 * Sidebar sections. Pages are built in Phase 9; until then each route renders a placeholder
 * that shows no metrics.
 */
export const NAV_ITEMS = [
  { to: "/", label: "Overview", end: true },
  { to: "/traces", label: "Traces" },
  { to: "/tools", label: "Tools & APIs" },
  { to: "/models", label: "Models & Cost" },
  { to: "/errors", label: "Errors" },
  { to: "/quality", label: "Quality" },
  { to: "/settings", label: "Settings" },
] as const;
