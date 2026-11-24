"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { apiPost } from "@/components/settings/settings-client";
import type { SettingsProject } from "@/lib/settings";

/** Create project/tenant export jobs; the worker builds the ZIP artifact. */
export function ExportsManager({
  tenantId,
  projects,
}: {
  tenantId: string;
  projects: SettingsProject[];
}) {
  const router = useRouter();
  const [projectId, setProjectId] = useState(projects[0]?.id ?? "");
  const [pending, setPending] = useState<"project" | "tenant" | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  async function create(scope: "project" | "tenant") {
    setFailure(null);
    if (scope === "project" && !projectId) {
      setFailure("请先选择一个项目");
      return;
    }
    setPending(scope);
    try {
      const result = await apiPost(
        scope === "project"
          ? `v1/projects/${encodeURIComponent(projectId)}/export`
          : `v1/tenants/${encodeURIComponent(tenantId)}/export`,
        {},
      );
      if (!result.ok) {
        setFailure(`${result.failure.code}: ${result.failure.message}`);
        return;
      }
      router.refresh();
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
      <label className="flex flex-col gap-1 text-xs font-semibold text-ink/60">
        项目
        <select
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
          className="min-w-56 rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        onClick={() => create("project")}
        disabled={pending !== null || !projectId}
        className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
      >
        {pending === "project" ? "创建中…" : "导出项目"}
      </button>
      <button
        type="button"
        onClick={() => create("tenant")}
        disabled={pending !== null}
        className="rounded-lg border border-ink/15 bg-white px-4 py-2 text-xs font-semibold text-ink disabled:opacity-50"
      >
        {pending === "tenant" ? "创建中…" : "导出租户"}
      </button>
      {failure ? <p className="text-xs text-rose-600">{failure}</p> : null}
    </div>
  );
}
