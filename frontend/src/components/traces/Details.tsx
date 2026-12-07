import type { ReactNode } from "react";

import { formatCurrency, formatNumber, formatScore, UNKNOWN } from "@/lib/format";
import { DIMENSION_LABELS, DIMENSIONS } from "@/types/analytics";
import type { ErrorInfo, Evaluation, Span } from "@/types/telemetry";

import { Card } from "../ui/Card";
import { StatusBadge } from "../ui/StatusBadge";

/** Prompt / response text. Rendered as plain text only, never as HTML. */
export function TextBlock({ label, text }: { label: string; text: string | null }) {
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</h3>
      {text === null ? (
        <p className="mt-1 text-sm text-slate-400">Not recorded</p>
      ) : (
        <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-slate-50 p-3 text-xs text-slate-800">
          {text}
        </pre>
      )}
    </div>
  );
}

export function ErrorBlock({ error }: { error: ErrorInfo }) {
  return (
    <div className="rounded-md bg-red-50 p-3 text-sm text-red-800">
      <p className="font-medium">{error.error_type}</p>
      {error.message ? <p className="mt-1 break-words">{error.message}</p> : null}
      {error.stack_trace ? (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs">Stack trace</summary>
          <pre className="mt-1 max-h-72 overflow-auto text-xs">{error.stack_trace}</pre>
        </details>
      ) : null}
    </div>
  );
}

const isDimension = (d: string): d is (typeof DIMENSIONS)[number] =>
  (DIMENSIONS as readonly string[]).includes(d);

export function EvaluationList({ evaluations }: { evaluations: Evaluation[] }) {
  const shown = evaluations.filter((e) => isDimension(e.dimension));
  if (shown.length === 0) return <p className="text-sm text-slate-400">Not evaluated</p>;
  return (
    <ul className="space-y-2 text-sm">
      {shown.map((e) => (
        <li key={e.id}>
          <div className="flex items-center gap-2">
            <span className="font-medium text-slate-700">
              {isDimension(e.dimension) ? DIMENSION_LABELS[e.dimension] : e.dimension}
            </span>
            <span className="tabular-nums">{formatScore(e.score)}</span>
            {e.status === "completed" ? null : <StatusBadge status={e.status} />}
          </div>
          {e.rationale ? <p className="text-slate-500">{e.rationale}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-sm text-slate-800">{children}</dd>
    </div>
  );
}

export function SpanDetailPanel({ span }: { span: Span }) {
  return (
    <Card title={`Span: ${span.name}`} actions={<StatusBadge status={span.status} />}>
      <div className="space-y-4">
        {span.error ? <ErrorBlock error={span.error} /> : null}
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Fact label="Kind">{span.kind}</Fact>
          <Fact label="Model">
            {span.model ? [span.provider, span.model].filter(Boolean).join(" / ") : UNKNOWN}
          </Fact>
          <Fact label="Input tokens">{formatNumber(span.input_tokens)}</Fact>
          <Fact label="Output tokens">{formatNumber(span.output_tokens)}</Fact>
          <Fact label="Total tokens">{formatNumber(span.total_tokens)}</Fact>
          <Fact label="Cached input tokens">{formatNumber(span.cached_input_tokens)}</Fact>
          <Fact label="Estimated cost">
            {formatCurrency(span.estimated_cost_usd, span.cost_status ? "unknown" : UNKNOWN)}
            {span.pricing_version === null ? null : (
              <span className="text-xs text-slate-500"> (price v{span.pricing_version})</span>
            )}
          </Fact>
          <Fact label="Provider-reported cost">
            {formatCurrency(span.reported_cost_usd, "not reported")}
          </Fact>
        </dl>
        {span.cost_status && span.cost_status !== "estimated" ? (
          <StatusBadge status={span.cost_status} />
        ) : null}
        <TextBlock label="Input" text={span.input} />
        <TextBlock label="Output" text={span.output} />
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Quality scores
          </h3>
          <EvaluationList evaluations={span.evaluations} />
        </div>
        {Object.keys(span.attributes).length > 0 ? (
          <TextBlock label="Attributes" text={JSON.stringify(span.attributes, null, 2)} />
        ) : null}
      </div>
    </Card>
  );
}
