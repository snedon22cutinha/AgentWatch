import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { queryKeys } from "@/api/queryKeys";
import { apiKeysApi } from "@/api/settings";
import { formatDateTime } from "@/lib/format";
import type { Project } from "@/types/project";
import type { ApiKey } from "@/types/settings";

import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { DataTable, type Column } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { FormField } from "../ui/FormField";
import { QueryBoundary } from "../ui/QueryBoundary";
import { FormError } from "./FormError";

const PAGE_SIZE = 20;

export function ApiKeysSection({ project }: { project: Project }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [offset, setOffset] = useState(0);
  const [confirming, setConfirming] = useState<string | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.apiKeys(project.id) });

  const query = useQuery({
    queryKey: queryKeys.apiKeys(project.id, offset),
    queryFn: ({ signal }) => apiKeysApi.list(project.id, { limit: PAGE_SIZE, offset }, signal),
  });
  // The raw key lives only in this mutation's result: not cached, gone once dismissed.
  const create = useMutation({
    mutationFn: () => apiKeysApi.create(project.id, name.trim()),
    gcTime: 0,
    onSuccess: async () => {
      setName("");
      await refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => apiKeysApi.revoke(project.id, id),
    onSuccess: async () => {
      setConfirming(null);
      await refresh();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) create.mutate();
  };

  const columns: Column<ApiKey>[] = [
    { key: "name", header: "Name", cell: (k) => k.name },
    { key: "prefix", header: "Key", cell: (k) => <code>{k.key_prefix}…</code> },
    { key: "created", header: "Created", cell: (k) => formatDateTime(k.created_at) },
    {
      key: "used",
      header: "Last used",
      cell: (k) => (k.last_used_at ? formatDateTime(k.last_used_at) : "Never"),
    },
    {
      key: "actions",
      header: "Status",
      cell: (k) => {
        if (k.revoked_at) return `Revoked ${formatDateTime(k.revoked_at)}`;
        if (confirming !== k.id) {
          return (
            <Button variant="secondary" size="sm" onClick={() => setConfirming(k.id)}>
              Revoke
            </Button>
          );
        }
        return (
          <span className="flex gap-2">
            <Button
              variant="danger"
              size="sm"
              loading={revoke.isPending}
              onClick={() => revoke.mutate(k.id)}
            >
              Confirm revoke
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setConfirming(null)}>
              Cancel
            </Button>
          </span>
        );
      },
    },
  ];

  return (
    <Card title={`API keys — ${project.name}`}>
      <div className="space-y-4">
        <form onSubmit={submit} aria-label="Create API key" className="flex items-end gap-3">
          <FormField
            label="Key name"
            value={name}
            maxLength={120}
            required
            onChange={(e) => setName(e.target.value)}
          />
          <Button type="submit" loading={create.isPending}>
            Create key
          </Button>
        </form>
        <FormError error={create.error ?? revoke.error} />
        {create.data ? <NewKey value={create.data.key} onDismiss={() => create.reset()} /> : null}
        <QueryBoundary query={query}>
          {(data) => (
            <DataTable
              caption="API keys"
              columns={columns}
              rows={data.items}
              rowKey={(k) => k.id}
              empty={<EmptyState title="No API keys yet" />}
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

function NewKey({ value, onDismiss }: { value: string; onDismiss: () => void }) {
  const [copied, setCopied] = useState<string | null>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied("Copied.");
    } catch {
      setCopied("Couldn't copy — select the key and copy it manually.");
    }
  };
  return (
    <div role="region" aria-label="New API key" className="rounded-md bg-amber-50 p-3 text-sm">
      <p className="font-medium text-amber-900">
        Copy this key now. It is shown once and cannot be retrieved again.
      </p>
      <code className="mt-2 block break-all rounded bg-white p-2">{value}</code>
      <div className="mt-2 flex items-center gap-2">
        <Button variant="secondary" size="sm" onClick={() => void copy()}>
          Copy
        </Button>
        <Button variant="secondary" size="sm" onClick={onDismiss}>
          Done
        </Button>
        <span role="status">{copied}</span>
      </div>
    </div>
  );
}
