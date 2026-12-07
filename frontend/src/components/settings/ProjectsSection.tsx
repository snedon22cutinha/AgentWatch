import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { projectsApi } from "@/api/projects";
import { queryKeys } from "@/api/queryKeys";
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
        {query.isSuccess && project ? <EditProject key={project.id} project={project} /> : null}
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
