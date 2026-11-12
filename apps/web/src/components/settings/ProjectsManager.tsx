"use client";

import Link from "next/link";
import { useState } from "react";

import type { SettingsProject } from "@/lib/settings";
import { apiDelete, apiPatch, apiPost } from "@/components/settings/settings-client";

const TEMPLATES = [
  { value: "", label: "空白项目" },
  { value: "discrete-manufacturing", label: "离散制造模板" },
  { value: "retail-supply-chain", label: "零售供应链模板" },
];

function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63);
}

type ProjectsManagerProps = {
  tenantId: string;
  canManage: boolean;
  isOwner: boolean;
  projects: SettingsProject[];
};

/**
 * Project administration (E4-T9). Creation installs a built-in template as
 * the draft; archiving is a soft delete that keeps the project readable.
 * Archiving requires owner/admin; renaming requires builder+ (server-side).
 */
export function ProjectsManager({ tenantId, canManage, isOwner, projects }: ProjectsManagerProps) {
  const [list, setList] = useState(projects);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [template, setTemplate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const response = await fetch("/api/backend/v1/projects", { cache: "no-store" });
    if (response.ok) {
      const all = (await response.json()) as SettingsProject[];
      setList(all.filter((project) => project.tenantId === tenantId));
    }
  }

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    const body: Record<string, unknown> = {
      tenantId,
      slug,
      name: name.trim() || slug,
    };
    if (template) {
      body.template = template;
    }
    const result = await apiPost("v1/projects", body);
    setBusy(false);
    if (!result.ok) {
      if (result.failure.code === "PROJECT_SLUG_TAKEN") {
        setError("项目标识已存在，请换一个 slug。");
      } else if (result.failure.code === "PROJECT_LIMIT_REACHED") {
        setError("已达每租户项目上限（默认 10）。");
      } else {
        setError(`创建失败：${result.failure.message}（${result.failure.code}）`);
      }
      return;
    }
    setNotice(`项目 ${slug} 已创建${template ? "，模板已装为草稿" : ""}。`);
    setName("");
    setSlug("");
    setTemplate("");
    await refresh();
  }

  async function rename(project: SettingsProject) {
    const next = window.prompt("新的项目名称", project.name);
    if (!next || next === project.name) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPatch(`v1/projects/${project.id}`, { name: next.trim() });
    setBusy(false);
    if (!result.ok) {
      setError(`改名失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice("项目名称已更新。");
    await refresh();
  }

  async function archive(project: SettingsProject) {
    if (!window.confirm(`归档项目 ${project.name}？归档后只读（不能发布/写数据/执行动作），仍可读取。`)) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiDelete(`v1/projects/${project.id}`);
    setBusy(false);
    if (!result.ok) {
      setError(`归档失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice(`项目 ${project.name} 已归档（只读）。`);
    await refresh();
  }

  return (
    <div className="flex flex-col gap-4">
      {canManage ? (
        <form onSubmit={create} className="flex flex-wrap items-end gap-3 rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
          <label className="block text-xs font-semibold text-ink/70">
            项目名称
            <input
              required
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setSlug(slugify(event.target.value));
              }}
              className="mt-1 block w-56 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <label className="block text-xs font-semibold text-ink/70">
            slug
            <input
              required
              value={slug}
              onChange={(event) => setSlug(slugify(event.target.value))}
              className="mt-1 block w-44 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <label className="block text-xs font-semibold text-ink/70">
            起始模板
            <select
              value={template}
              onChange={(event) => setTemplate(event.target.value)}
              className="mt-1 block w-44 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent"
            >
              {TEMPLATES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={busy || !slug}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
          >
            创建项目
          </button>
        </form>
      ) : null}

      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
      ) : null}
      {notice ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{notice}</p>
      ) : null}

      <div className="flex flex-col gap-3">
        {list.map((project) => {
          const archived = project.status === "archived";
          return (
            <div key={project.id} className="flex flex-wrap items-center gap-3 rounded-2xl border border-ink/10 bg-white px-4 py-3 shadow-sm">
              <div className="min-w-48">
                <div className="flex items-center gap-2">
                  <Link
                    href={`/w/${project.tenantSlug}/${project.slug}/ontology`}
                    className="font-medium hover:text-accent"
                  >
                    {project.name}
                  </Link>
                  {archived ? (
                    <span className="rounded-full bg-ink/10 px-2 py-0.5 text-[10px] font-semibold text-ink/50">
                      已归档
                    </span>
                  ) : null}
                  {project.templateSource ? (
                    <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-semibold text-sky-700">
                      {project.templateSource}
                    </span>
                  ) : null}
                </div>
                <div className="text-xs text-ink/50">{project.slug}</div>
              </div>
              <div className="ml-auto flex flex-wrap gap-2">
                <Link
                  href={`/w/${project.tenantSlug}/${project.slug}/ontology`}
                  className="rounded-lg border border-ink/15 px-3 py-1 text-xs font-medium text-ink/70 hover:bg-ink/5"
                >
                  打开
                </Link>
                {canManage && !archived ? (
                  <button
                    type="button"
                    onClick={() => rename(project)}
                    disabled={busy}
                    className="rounded-lg border border-ink/15 px-3 py-1 text-xs font-medium text-ink/70 hover:bg-ink/5 disabled:opacity-50"
                  >
                    改名
                  </button>
                ) : null}
                {isOwner && !archived ? (
                  <button
                    type="button"
                    onClick={() => archive(project)}
                    disabled={busy}
                    className="rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                  >
                    归档
                  </button>
                ) : null}
              </div>
            </div>
          );
        })}
        {list.length === 0 ? (
          <p className="rounded-2xl border border-ink/10 bg-white px-4 py-6 text-center text-sm text-ink/50 shadow-sm">
            还没有项目。
          </p>
        ) : null}
      </div>
    </div>
  );
}
