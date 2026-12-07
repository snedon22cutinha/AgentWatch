/**
 * Sidebar groups, separated by a rule and left unnamed: the summary, what ran, how it performed.
 * Settings sits apart at the foot of the sidebar.
 */
export const NAV_GROUPS = [
  [{ to: "/", label: "Overview", end: true }],
  [
    { to: "/traces", label: "Traces" },
    { to: "/errors", label: "Errors" },
  ],
  [
    { to: "/tools", label: "Tools & APIs" },
    { to: "/models", label: "Models & Cost" },
    { to: "/quality", label: "Quality" },
  ],
  [{ to: "/settings", label: "Settings" }],
] as const;
