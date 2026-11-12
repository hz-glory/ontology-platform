import { cache } from "react";

import {
  fetchActionTypes,
  fetchDevContext,
  fetchLinkTypes,
  fetchObjectTypes,
  fetchVersion,
  fetchVersions,
  isApiError,
} from "@/lib/api";
import type {
  ActionTypeIndex,
  LinkTypeIndex,
  ObjectTypeIndex,
  VersionSummary,
} from "@/lib/api";
import { authEnforced } from "@/lib/session";
import { fetchSessionContext } from "@/lib/session-context";
import type { SharedPropertyType } from "@/lib/object-data";

export const SEED_TENANT_SLUG = "acme";
export const SEED_PROJECT_SLUG = "retail-supply-chain";

// E8 制造业 demo 数据（make demo-data）所在的演示项目；演示入口页面优先指向它，
// 解析失败时回退到 E1 的 retail seed（SEED_ONTOLOGY_PATH）。
export const DEMO_TENANT_SLUG = SEED_TENANT_SLUG;
export const DEMO_PROJECT_SLUG = "manufacturing-demo";

// 会话上下文：认证模式（AUTH_ENFORCE=1 或 AUTH_MODE=jwt）下用会话 cookie 解析
// 等价 DevContext；dev 模式仍走 dev-context 端点。
export const getDevContext = cache(async (tenantSlug: string, projectSlug: string) => {
  if (authEnforced()) {
    return fetchSessionContext(tenantSlug, projectSlug);
  }
  return fetchDevContext(tenantSlug, projectSlug);
});

export const getObjectTypes = cache(async (projectId: string): Promise<ObjectTypeIndex[]> => {
  return (await fetchObjectTypes(projectId)).objectTypes;
});

// 已发布本体中可用的对象类型名集合；本体不可读（未发布 / API 不可达）时返回 null，
// 调用方应保持原有行为（照常尝试数据读取）。
export const getKnownObjectTypes = cache(async (projectId: string): Promise<Set<string> | null> => {
  try {
    const result = await fetchObjectTypes(projectId);
    return new Set(result.objectTypes.map((item) => item.apiName));
  } catch {
    return null;
  }
});

export const getLinkTypes = cache(async (projectId: string): Promise<LinkTypeIndex[]> => {
  return (await fetchLinkTypes(projectId)).linkTypes;
});

export const getActionTypes = cache(async (projectId: string): Promise<ActionTypeIndex[]> => {
  return (await fetchActionTypes(projectId)).actionTypes;
});

export const getVersions = cache(async (projectId: string): Promise<VersionSummary[]> => {
  return (await fetchVersions(projectId)).versions;
});

export const getPublishedSharedPropertyTypes = cache(
  async (projectId: string): Promise<SharedPropertyType[]> => {
    const versions = await getVersions(projectId);
    const published = versions.find((version) => version.status === "published");
    if (!published) {
      return [];
    }
    const detail = await fetchVersion(projectId, published.version);
    const spec = detail.schema?.spec;
    if (!spec || typeof spec !== "object") {
      return [];
    }
    const shared = (spec as { sharedPropertyTypes?: unknown }).sharedPropertyTypes;
    return Array.isArray(shared) ? (shared as SharedPropertyType[]) : [];
  },
);

export function ontologyBasePath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(projectSlug)}/ontology`;
}

export function controlTowerPath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(projectSlug)}/control-tower`;
}

export function orderListPath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(projectSlug)}/orders`;
}

export function qualityPath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(projectSlug)}/quality`;
}

export function supplyRiskPath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(
    projectSlug,
  )}/supply-risk`;
}

export function order360Path(
  tenantSlug: string,
  projectSlug: string,
  orderKey: string,
): string {
  return `${orderListPath(tenantSlug, projectSlug)}/${encodeURIComponent(orderKey)}`;
}

export function findVersion(
  versions: VersionSummary[],
  status: string,
): VersionSummary | null {
  return versions.find((version) => version.status === status) ?? null;
}

export async function loadPublishedObjectTypes(projectId: string): Promise<ObjectTypeIndex[]> {
  try {
    return await getObjectTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export async function loadPublishedLinkTypes(projectId: string): Promise<LinkTypeIndex[]> {
  try {
    return await getLinkTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export async function loadPublishedActionTypes(projectId: string): Promise<ActionTypeIndex[]> {
  try {
    return await getActionTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export const SEED_ONTOLOGY_PATH = ontologyBasePath(SEED_TENANT_SLUG, SEED_PROJECT_SLUG);
export const SEED_EDITOR_PATH = `${SEED_ONTOLOGY_PATH}/editor`;

export const getDemoPath = cache(async (): Promise<string> => {
  try {
    // jwt/enforce 模式下 demo 入口也依赖会话（fetchDevContext 会 404），
    // 直接跳登录让会话解析走统一链路。
    if (authEnforced()) {
      return "/login";
    }
    const context = await fetchDevContext(DEMO_TENANT_SLUG, DEMO_PROJECT_SLUG);
    return ontologyBasePath(context.tenant.slug, context.project.slug);
  } catch {
    // demo 项目不存在（只跑过 make seed）或 API 不可达时，回落到 seed 入口，
    // 保证首页在本体/演示数据不可用的情况下仍能打开。
    return SEED_ONTOLOGY_PATH;
  }
});
