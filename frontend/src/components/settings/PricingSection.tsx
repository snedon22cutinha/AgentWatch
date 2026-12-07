import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { queryKeys } from "@/api/queryKeys";
import { pricingApi } from "@/api/settings";
import { formatDateTime, formatNumber, formatPrice, UNKNOWN } from "@/lib/format";
import type { Project } from "@/types/project";
import type { Pricing, PricingCreate } from "@/types/settings";

import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { DataTable, type Column } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { FormField } from "../ui/FormField";
import { QueryBoundary } from "../ui/QueryBoundary";
import { FormError } from "./FormError";

const PAGE_SIZE = 20;

const EMPTY = {
  provider: "",
  model: "",
  input: "",
  output: "",
  cached: "",
  effectiveFrom: "",
  note: "",
  matchPrefix: false,
};

/** Blank optional fields are omitted. Prices stay strings so no precision is lost. */
function toRequest(f: typeof EMPTY): PricingCreate {
  return {
    provider: f.provider.trim(),
    model: f.model.trim(),
    match_prefix: f.matchPrefix,
    input_price_per_mtok: f.input.trim(),
    output_price_per_mtok: f.output.trim(),
    cached_input_price_per_mtok: f.cached.trim() || undefined,
    effective_from: f.effectiveFrom ? new Date(f.effectiveFrom).toISOString() : undefined,
    source_note: f.note.trim() || undefined,
  };
}

export function PricingSection({ project }: { project: Project }) {
  const client = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  const [offset, setOffset] = useState(0);
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.pricing(project.id) });
  const query = useQuery({
    queryKey: queryKeys.pricing(project.id, offset),
    queryFn: ({ signal }) => pricingApi.list(project.id, { limit: PAGE_SIZE, offset }, signal),
  });
  const create = useMutation({
    mutationFn: () => pricingApi.create(project.id, toRequest(form)),
    onSuccess: async () => {
      setForm(EMPTY);
      await refresh();
    },
  });
  const retire = useMutation({
    mutationFn: (id: string) => pricingApi.retire(project.id, id, new Date().toISOString()),
    onSuccess: refresh,
  });
  const recalculate = useMutation({
    mutationFn: () => pricingApi.recalculate(project.id),
    // Costs shown on other pages changed.
    onSuccess: () => client.invalidateQueries(),
  });

  const text = (key: Exclude<keyof typeof EMPTY, "matchPrefix">) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) =>
      setForm((f) => ({ ...f, [key]: e.target.value })),
  });
  const price = { type: "number", min: 0, step: "any" } as const;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate();
  };

  const columns: Column<Pricing>[] = [
    {
      key: "model",
      header: "Model",
      cell: (p) => `${p.provider} / ${p.model}${p.match_prefix ? "*" : ""}`,
    },
    {
      key: "in",
      header: "Input /1M",
      align: "right",
      cell: (p) => formatPrice(p.input_price_per_mtok),
    },
    {
      key: "out",
      header: "Output /1M",
      align: "right",
      cell: (p) => formatPrice(p.output_price_per_mtok),
    },
    {
      key: "cached",
      header: "Cached /1M",
      align: "right",
      cell: (p) => formatPrice(p.cached_input_price_per_mtok),
    },
    { key: "version", header: "Version", align: "right", cell: (p) => p.version },
    { key: "from", header: "From", cell: (p) => formatDateTime(p.effective_from) },
    {
      key: "to",
      header: "Until",
      cell: (p) => (p.effective_to ? formatDateTime(p.effective_to) : UNKNOWN),
    },
    { key: "scope", header: "Scope", cell: (p) => p.scope },
    {
      key: "actions",
      header: "",
      cell: (p) =>
        canEdit && p.scope === "project" && p.effective_to === null ? (
          <Button
            variant="secondary"
            size="sm"
            loading={retire.isPending && retire.variables === p.id}
            onClick={() => retire.mutate(p.id)}
          >
            Retire
          </Button>
        ) : null,
    },
  ];

  const canEdit = project.role === "owner";
  const result = recalculate.data;
  return (
    <Card
      title={`Model pricing — ${project.name}`}
      actions={
        canEdit ? (
          <Button
            variant="secondary"
            size="sm"
            loading={recalculate.isPending}
            onClick={() => recalculate.mutate()}
          >
            Estimate missing costs
          </Button>
        ) : null
      }
    >
      <div className="space-y-4">
        {result ? (
          <p role="status" className="text-sm text-slate-700">
            Checked {formatNumber(result.examined)} spans: {formatNumber(result.changed)} updated,{" "}
            {formatNumber(result.no_pricing)} still without a price, {formatNumber(result.no_usage)}{" "}
            without token usage.
          </p>
        ) : null}
        {canEdit ? (
          <form onSubmit={submit} aria-label="Add model price" className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <FormField label="Provider" required maxLength={80} {...text("provider")} />
              <FormField label="Model name" required maxLength={160} {...text("model")} />
              <FormField label="Input price (USD per 1M)" required {...price} {...text("input")} />
              <FormField
                label="Output price (USD per 1M)"
                required
                {...price}
                {...text("output")}
              />
              <FormField label="Cached input price (optional)" {...price} {...text("cached")} />
              <FormField
                label="Effective from (optional)"
                type="datetime-local"
                hint="Defaults to now. Backdate a first price to cover older spans."
                {...text("effectiveFrom")}
              />
              <FormField label="Source note (optional)" maxLength={2000} {...text("note")} />
              <label className="flex items-center gap-2 pt-6 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={form.matchPrefix}
                  onChange={(e) => setForm((f) => ({ ...f, matchPrefix: e.target.checked }))}
                />
                Apply to models starting with this name
              </label>
            </div>
            <Button type="submit" loading={create.isPending}>
              Add price
            </Button>
          </form>
        ) : null}
        <FormError error={create.error ?? retire.error ?? recalculate.error} />
        <QueryBoundary query={query}>
          {(data) => (
            <DataTable
              caption="Model prices"
              columns={columns}
              rows={data.items}
              rowKey={(p) => p.id}
              empty={
                <EmptyState
                  title="No prices configured"
                  description="Without a price, estimated cost stays unknown."
                />
              }
              pagination={{
                total: data.total,
                limit: PAGE_SIZE,
                offset,
                onOffsetChange: setOffset,
              }}
            />
          )}
        </QueryBoundary>
      </div>
    </Card>
  );
}
