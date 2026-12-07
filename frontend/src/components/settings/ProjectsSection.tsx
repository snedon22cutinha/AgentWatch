import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { projectsApi } from "@/api/projects";
import { queryKeys } from "@/api/queryKeys";
import { useAuth } from "@/auth/useAuth";
import { useCurrentProject } from "@/hooks/useCurrentProject";
import type { Project } from "@/types/project";

import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { FormField } from "../ui/FormField";
import { FormError } from "./FormError";

export function ProjectsSection() {
  const { project, query, selectProject } = useCurrentProject();
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const create = useMutation({
    mutationFn: () =>
      projectsApi.create({ name: name.trim(), description: description.trim() || null }),
    onSuccess: async (created) => {
      setName("");
      setDescription("");
      await client.invalidateQueries({ queryKey: queryKeys.projects.all });
      selectProject(created.id);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) create.mutate();
  };

  return (
    <Card title="Projects">
      <div className="space-y-6">
        <form onSubmit={submit} aria-label="Create project" className="space-y-3">
          <div className="grid items-end gap-3 sm:grid-cols-[1fr_2fr_auto]">
            <FormField
              label="New project name"
              value={name}
              maxLength={120}
              required
              onChange={(e) => setName(e.target.value)}
            />
            <FormField
              label="Description (optional)"
              value={description}
              maxLength={2000}
              onChange={(e) => setDescription(e.target.value)}
            />
            <Button type="submit" loading={create.isPending}>
              Create project
            </Button>
          </div>
          <FormError error={create.error} />
        </form>
        {query.isSuccess && project ? (
          project.role === "owner" ? (
            <EditProject key={project.id} project={project} />
          ) : (
            <SharedProject key={project.id} project={project} />
          )
        ) : null}
      </div>
    </Card>
  );
}

function EditProject({ project }: { project: Project }) {
  const client = useQueryClient();
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const [confirm, setConfirm] = useState("");
  const refresh = () => client.invalidateQueries({ queryKey: queryKeys.projects.all });
  const update = useMutation({
    mutationFn: () =>
      projectsApi.update(project.id, {
        name: name.trim(),
        description: description.trim() || null,
      }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => projectsApi.remove(project.id),
    onSuccess: refresh,
  });

  return (
    <div className="space-y-4 border-t border-slate-100 pt-4">
      <form
        aria-label="Edit project"
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) update.mutate();
        }}
      >
        <div className="grid items-end gap-3 sm:grid-cols-[1fr_2fr_auto]">
          <FormField
            label="Selected project name"
            value={name}
            maxLength={120}
            required
            onChange={(e) => setName(e.target.value)}
          />
          <FormField
            label="Selected project description"
            value={description}
            maxLength={2000}
            onChange={(e) => setDescription(e.target.value)}
          />
          <Button type="submit" variant="secondary" loading={update.isPending}>
            Save
          </Button>
        </div>
        <FormError error={update.error} />
        {update.isSuccess ? (
          <p role="status" className="text-sm text-emerald-700">
            Saved.
          </p>
        ) : null}
      </form>
      <RetentionForm project={project} />
      <details>
        <summary className="cursor-pointer text-sm text-red-700">Delete this project</summary>
        <div className="mt-2 space-y-2">
          <p className="text-sm text-slate-600">
            This permanently deletes “{project.name}” with all its traces, API keys and prices.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <FormField
              label="Type the project name to confirm"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
            <Button
              variant="danger"
              disabled={confirm !== project.name}
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete project
            </Button>
          </div>
          <FormError error={remove.error} />
        </div>
      </details>
    </div>
  );
}

function RetentionForm({ project }: { project: Project }) {
  const client = useQueryClient();
  const saved = project.retention_days;
  const [days, setDays] = useState(saved === null ? "" : String(saved));
  const [confirmed, setConfirmed] = useState(false);
  const next = days.trim() === "" ? null : Number(days);
  // Turning retention on, or shortening it, destroys data: ask first.
  const deletes = next !== null && (saved === null || next < saved);
  const save = useMutation({
    mutationFn: () => projectsApi.update(project.id, { retention_days: next }),
    onSuccess: async () => {
      setConfirmed(false);
      await client.invalidateQueries({ queryKey: queryKeys.projects.all });
    },
  });

  return (
    <form
      aria-label="Data retention"
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="flex flex-wrap items-end gap-3">
        <FormField
          label="Keep telemetry for (days)"
          type="number"
          min={1}
          max={3650}
          step={1}
          value={days}
          hint="Leave empty to keep everything."
          onChange={(e) => {
            setDays(e.target.value);
            setConfirmed(false);
          }}
        />
        <Button
          type="submit"
          variant="secondary"
          disabled={next === saved || (deletes && !confirmed)}
          loading={save.isPending}
        >
          Save retention
        </Button>
      </div>
      {deletes && next !== saved ? (
        <label className="flex items-center gap-2 text-sm text-red-700">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          Permanently delete traces older than {next} days (applied within an hour)
        </label>
      ) : null}
      <FormError error={save.error} />
    </form>
  );
}

function SharedProject({ project }: { project: Project }) {
  const client = useQueryClient();
  const { user } = useAuth();
  const [confirming, setConfirming] = useState(false);
  const leave = useMutation({
    mutationFn: () => projectsApi.removeMember(project.id, user?.id ?? ""),
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.projects.all }),
  });
  return (
    <div className="space-y-2 border-t border-slate-100 pt-4 text-sm text-slate-600">
      <p>
        You have view-only access to “{project.name}”. Its owner manages settings, keys and members.
      </p>
      {confirming ? (
        <span className="flex gap-2">
          <Button
            variant="danger"
            size="sm"
            loading={leave.isPending}
            onClick={() => leave.mutate()}
          >
            Confirm leave
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
        </span>
      ) : (
        <Button variant="secondary" size="sm" onClick={() => setConfirming(true)}>
          Leave project
        </Button>
      )}
      <FormError error={leave.error} />
    </div>
  );
}
