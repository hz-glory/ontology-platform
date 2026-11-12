"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

type SwitcherProject = {
  id: string;
  tenantSlug: string;
  slug: string;
  name: string;
  status: string;
};

/**
 * Top-nav project switcher (E4-T9, PRD 5.3). Loads the current tenant's
 * projects through the BFF proxy and navigates between them.
 */
export function ProjectSwitcher({ tenantSlug, projectSlug }: { tenantSlug: string; projectSlug: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<SwitcherProject[] | null>(null);
  const [current, setCurrent] = useState(projectSlug);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const response = await fetch("/api/backend/v1/projects", { cache: "no-store" });
        if (!response.ok || cancelled) {
          return;
        }
        const all = (await response.json()) as SwitcherProject[];
        setProjects(all.filter((project) => project.tenantSlug === tenantSlug));
      } catch {
        // switcher degrades to plain text on API errors
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [tenantSlug]);

  if (projects === null || projects.length <= 1) {
    return <span className="text-xs text-white/50">{projectSlug}</span>;
  }

  const currentName = projects.find((project) => project.slug === current)?.name ?? current;

  return (
    <span className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex items-center gap-1 rounded-full border border-white/20 px-3 py-1 text-xs font-medium text-white/80 transition hover:bg-white/10"
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        {currentName}
        <span aria-hidden className="text-white/40">
          ▾
        </span>
      </button>
      {open ? (
        <ul
          role="listbox"
          className="absolute left-0 z-50 mt-1 w-56 rounded-xl border border-ink/10 bg-white py-1 shadow-lg"
        >
          {projects.map((project) => (
            <li key={project.id}>
              <button
                type="button"
                role="option"
                aria-selected={project.slug === current}
                disabled={project.status === "archived"}
                onClick={() => {
                  setOpen(false);
                  setCurrent(project.slug);
                  router.push(`/w/${tenantSlug}/${project.slug}/ontology`);
                }}
                className={`flex w-full items-center gap-2 px-3 py-2 text-left text-xs transition hover:bg-ink/5 disabled:cursor-not-allowed disabled:opacity-40 ${
                  project.slug === current ? "font-semibold text-ink" : "text-ink/70"
                }`}
              >
                {project.name}
                {project.status === "archived" ? (
                  <span className="ml-auto text-[10px] text-ink/40">已归档</span>
                ) : null}
              </button>
            </li>
          ))}
          <li className="border-t border-ink/5">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                router.push(`/w/${tenantSlug}/projects`);
              }}
              className="w-full px-3 py-2 text-left text-xs text-accent hover:underline"
            >
              管理项目…
            </button>
          </li>
        </ul>
      ) : null}
    </span>
  );
}
