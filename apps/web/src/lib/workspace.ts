/**
 * Workspace read helpers (P0-1).
 *
 * Tenant home / project home need the caller's tenant + project lists and a
 * few cross-project counters. Everything goes through ``settingsGet`` so the
 * reads carry the session bearer when auth is enforced; dev mode keeps using
 * the development principal.
 */

import { cache } from "react";
import { cookies } from "next/headers";

import { fetchActionExecutions, fetchApprovalInbox } from "@/lib/api";
import type { ActionExecution } from "@/lib/api";
import { LAST_WORKSPACE_COOKIE } from "@/lib/session";
import {
  getProjects,
  settingsGet,
  type SettingsProject,
  type SettingsTenant,
} from "@/lib/settings";

export const listTenants = cache(async (): Promise<SettingsTenant[]> => {
  return settingsGet<SettingsTenant[]>("/api/v1/tenants");
});

export const loadTenant = cache(
  async (tenantSlug: string): Promise<SettingsTenant | null> => {
    const tenants = await listTenants();
    return tenants.find((tenant) => tenant.slug === tenantSlug) ?? null;
  },
);

export const loadProjects = cache(async (tenantId: string): Promise<SettingsProject[]> => {
  return getProjects(tenantId);
});

/** Pending approvals for a project, or null when the API cannot answer. */
export const pendingApprovalCount = cache(
  async (projectId: string): Promise<number | null> => {
    try {
      return (await fetchApprovalInbox(projectId, { limit: 1 })).total;
    } catch {
      return null;
    }
  },
);

export const recentExecutions = cache(
  async (projectId: string, limit = 5): Promise<ActionExecution[]> => {
    try {
      return (await fetchActionExecutions(projectId, { limit })).items;
    } catch {
      return [];
    }
  },
);

export type WorkspaceProjectSummary = SettingsProject & {
  pendingApprovals: number | null;
  lastExecution: ActionExecution | null;
};

export const summarizeProject = cache(
  async (project: SettingsProject): Promise<WorkspaceProjectSummary> => {
    const [pending, executions] = await Promise.all([
      pendingApprovalCount(project.id),
      recentExecutions(project.id, 1),
    ]);
    return {
      ...project,
      pendingApprovals: pending,
      lastExecution: executions[0] ?? null,
    };
  },
);

export type WorkspaceActivity = {
  project: SettingsProject;
  execution: ActionExecution;
};

/** Merge the most recent executions of several projects, newest first. */
export async function tenantActivity(
  projects: SettingsProject[],
  limit = 8,
): Promise<WorkspaceActivity[]> {
  const batches = await Promise.all(
    projects.map(async (project) => {
      const executions = await recentExecutions(project.id, limit);
      return executions.map((execution) => ({ project, execution }));
    }),
  );
  return batches
    .flat()
    .sort(
      (left, right) =>
        new Date(right.execution.createdAt).getTime() -
        new Date(left.execution.createdAt).getTime(),
    )
    .slice(0, limit);
}

/** Last workspace path recorded by the middleware, if any. */
export async function readLastWorkspace(): Promise<string | null> {
  const store = await cookies();
  return store.get(LAST_WORKSPACE_COOKIE)?.value ?? null;
}
