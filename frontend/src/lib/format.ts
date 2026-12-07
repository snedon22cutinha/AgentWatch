/**
 * Display formatters. null/undefined means "unknown / not reported" (CLAUDE.md rule 4) and is
 * rendered as an em dash or "unknown", never as 0.
 */

export const UNKNOWN = "—";

type Maybe<T> = T | null | undefined;

const integerFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const compactFmt = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 1,
});

export function formatNumber(value: Maybe<number>, opts: { compact?: boolean } = {}): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return UNKNOWN;
  return opts.compact && Math.abs(value) >= 10_000
    ? compactFmt.format(value)
    : integerFmt.format(value);
}

/** Money arrives as a decimal string (Numeric(18,8)) or number. */
export function formatCurrency(value: Maybe<number | string>, unknownLabel = "unknown"): string {
  if (value === null || value === undefined || value === "") return unknownLabel;
  const n = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(n)) return unknownLabel;
  if (n === 0) return "$0.00";
  const abs = Math.abs(n);
  const digits = abs < 0.01 ? 4 : 2;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: abs < 0.0001 ? 6 : digits,
  }).format(n);
}

/** Durations are stored in milliseconds. */
export function formatDuration(ms: Maybe<number>): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return UNKNOWN;
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes}m ${seconds}s`;
}

/** Ratio in [0, 1] → "97.5%". */
export function formatPercent(ratio: Maybe<number>, digits = 1): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) return UNKNOWN;
  return `${(ratio * 100).toFixed(digits)}%`;
}

export function formatDateTime(iso: Maybe<string>): string {
  if (!iso) return UNKNOWN;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return UNKNOWN;
  return d.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Quality scores are normalised to 0..1. */
export function formatScore(score: Maybe<number>): string {
  if (score === null || score === undefined || !Number.isFinite(score)) return UNKNOWN;
  return score.toFixed(2);
}

/** Price per 1M tokens: a decimal string, shown without padding zeros or rounding. */
export function formatPrice(value: Maybe<string>): string {
  if (value === null || value === undefined || value === "") return UNKNOWN;
  return `$${value.includes(".") ? value.replace(/\.?0+$/, "") : value}`;
}
