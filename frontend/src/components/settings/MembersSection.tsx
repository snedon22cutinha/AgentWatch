import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { projectsApi } from "@/api/projects";
import { queryKeys } from "@/api/queryKeys";
import { formatDateTime } from "@/lib/format";
import type { Member, Project } from "@/types/project";

import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { DataTable, type Column } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { FormField } from "../ui/FormField";
import { QueryBoundary } from "../ui/QueryBoundary";
import { FormError } from "./FormError";

export function MembersSection({ project }: { project: Project }) {
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.members(project.id) });
  const query = useQuery({
    queryKey: queryKeys.members(project.id),
    queryFn: ({ signal }) => projectsApi.members(project.id, signal),
  });
  const add = useMutation({
    mutationFn: () => projectsApi.addMember(project.id, email.trim()),
    onSuccess: async () => {
      setEmail("");
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (userId: string) => projectsApi.removeMember(project.id, userId),
    onSuccess: refresh,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (email.trim()) add.mutate();
  };

  const columns: Column<Member>[] = [
    { key: "email", header: "Email", cell: (m) => m.email },
    { key: "name", header: "Name", cell: (m) => m.full_name ?? "—" },
    { key: "added", header: "Added", cell: (m) => formatDateTime(m.added_at) },
    {
      key: "actions",
      header: "",
      cell: (m) => (
        <Button
          variant="secondary"
          size="sm"
          loading={remove.isPending && remove.variables === m.user_id}
          onClick={() => remove.mutate(m.user_id)}
        >
          Remove
        </Button>
      ),
    },
  ];

  return (
    <Card title={`Viewers — ${project.name}`}>
      <div className="space-y-4">
        <p className="text-sm text-slate-600">
          Viewers can see this project's traces, prompts, responses and costs. They cannot change
          anything.
        </p>
        <form onSubmit={submit} aria-label="Add viewer" className="flex items-end gap-3">
          <FormField
            label="Account email"
            type="email"
            value={email}
            required
            onChange={(e) => setEmail(e.target.value)}
          />
          <Button type="submit" loading={add.isPending}>
            Add viewer
          </Button>
        </form>
        <FormError error={add.error ?? remove.error} />
        <QueryBoundary query={query}>
          {(members) => (
            <DataTable
              caption="Viewers"
              columns={columns}
              rows={members}
              rowKey={(m) => m.user_id}
              empty={<EmptyState title="Only you can see this project" />}
            />
          )}
        </QueryBoundary>
      </div>
    </Card>
  );
}
