"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

const inputClass =
  "mt-1 w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm text-ink outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20";
const labelClass = "block text-xs font-semibold text-ink/70";
const buttonClass =
  "rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:cursor-not-allowed disabled:opacity-50";
const errorClass =
  "rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700";

type MePayload = { id?: string; tenant_id?: string | null; email?: string };

type TenantSummary = { id: string; slug: string; name: string };

type ProjectSummary = {
  id: string;
  tenantId: string;
  tenantSlug: string;
  slug: string;
  name: string;
  status: string;
};

type DraftPayload = { revision: number; schema?: Record<string, unknown> };

const TEMPLATES = [
  { value: "", label: "空白项目（自己建模）" },
  { value: "discrete-manufacturing", label: "离散制造模板（ERP/MES/质量）" },
  { value: "retail-supply-chain", label: "零售供应链模板（订单/库存/供应商）" },
];

const DATA_TYPES = ["string", "integer", "double", "boolean", "date", "timestamp"] as const;

function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63);
}

async function callBackend(
  path: string,
  init?: { method?: string; body?: unknown; ifMatch?: string },
): Promise<{ ok: boolean; status: number; payload: unknown }> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (init?.ifMatch) {
    headers["If-Match"] = init.ifMatch;
  }
  const response = await fetch(`/api/backend/${path}`, {
    method: init?.method ?? "GET",
    headers,
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  return { ok: response.ok, status: response.status, payload };
}

function errorCode(payload: unknown): string {
  const error = (payload as { error?: { code?: string } })?.error;
  return error?.code ?? "UNKNOWN";
}

function stepLabel(step: number): string {
  return ["租户信息", "创建项目", "首个对象类型", "完成"][step - 1] ?? "";
}

export function OnboardingWizard() {
  const [step, setStep] = useState(1);
  const [loading, setLoading] = useState(true);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [me, setMe] = useState<MePayload | null>(null);
  const [tenant, setTenant] = useState<TenantSummary | null>(null);
  const [tenantName, setTenantName] = useState("");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);

  const [projectName, setProjectName] = useState("");
  const [projectSlug, setProjectSlug] = useState("");
  const [template, setTemplate] = useState("");
  const [created, setCreated] = useState<ProjectSummary | null>(null);

  const [objectApiName, setObjectApiName] = useState("");
  const [objectDisplayName, setObjectDisplayName] = useState("");
  const [attr1, setAttr1] = useState({ name: "name", type: "string" });
  const [attr2, setAttr2] = useState({ name: "", type: "string" });

  const tenantSlug = useMemo(() => tenant?.slug ?? "", [tenant]);
  const workspaceBase = created ? `/w/${tenantSlug}/${created.slug}` : null;

  const load = useCallback(async () => {
    setLoading(true);
    const meResponse = await fetch("/api/auth/me", { cache: "no-store" });
    if (meResponse.status === 401) {
      setNeedsLogin(true);
      setLoading(false);
      return;
    }
    const mePayload = (await meResponse.json().catch(() => ({}))) as MePayload;
    setMe(mePayload);
    const tenantsResponse = await callBackend("v1/tenants");
    const tenantList = Array.isArray(tenantsResponse.payload) ? tenantsResponse.payload : [];
    const tenantId = mePayload.tenant_id ?? "";
    const match = tenantList.find((item) => (item as TenantSummary).id === tenantId) as
      | TenantSummary
      | undefined;
    setTenant(match ?? null);
    setTenantName(match?.name ?? "");
    const projectsResponse = await callBackend("v1/projects");
    const projectList = Array.isArray(projectsResponse.payload) ? projectsResponse.payload : [];
    setProjects(
      projectList.filter((item) => (item as ProjectSummary).tenantId === tenantId) as ProjectSummary[],
    );
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function renameTenant() {
    if (!tenant || !tenantName.trim()) {
      return;
    }
    setBusy(true);
    setError(null);
    const { ok, payload } = await callBackend(`v1/tenants/${tenant.id}`, {
      method: "PATCH",
      body: { name: tenantName.trim() },
    });
    setBusy(false);
    if (!ok) {
      setError(`租户改名失败（${errorCode(payload)}）`);
      return;
    }
    await load();
    setStep(2);
  }

  async function createProject() {
    if (!me?.tenant_id) {
      return;
    }
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {
      tenantId: me.tenant_id,
      slug: projectSlug,
      name: projectName.trim() || projectSlug,
    };
    if (template) {
      body.template = template;
    }
    const { ok, status, payload } = await callBackend("v1/projects", {
      method: "POST",
      body,
    });
    setBusy(false);
    if (!ok) {
      const code = errorCode(payload);
      if (code === "PROJECT_SLUG_TAKEN") {
        setError("项目标识已被占用，换一个 slug 再试。");
      } else if (code === "PROJECT_LIMIT_REACHED") {
        setError("已达每租户项目上限（默认 10），可先使用现有项目。");
      } else {
        setError(`创建项目失败（${code}）`);
      }
      return;
    }
    const project = payload as ProjectSummary;
    setCreated(project);
    setStep(3);
  }

  async function createObjectType() {
    if (!created) {
      return;
    }
    setBusy(true);
    setError(null);
    const draftResponse = await callBackend(
      `v1/projects/${created.id}/ontology/draft`,
    );
    if (!draftResponse.ok) {
      setBusy(false);
      setError(`读取草稿失败（${errorCode(draftResponse.payload)}）`);
      return;
    }
    const draft = draftResponse.payload as DraftPayload;
    const pack = { ...(draft.schema ?? {}) };
    const spec = { ...((pack.spec as Record<string, unknown>) ?? {}) };
    const existing = Array.isArray(spec.objectTypes) ? spec.objectTypes : [];
    const properties: Array<Record<string, unknown>> = [
      { apiName: "id", displayName: "ID", dataType: { type: "string" }, required: true, unique: true },
      {
        apiName: attr1.name,
        displayName: attr1.name,
        dataType: { type: attr1.type },
      },
    ];
    if (attr2.name.trim()) {
      properties.push({
        apiName: attr2.name.trim(),
        displayName: attr2.name.trim(),
        dataType: { type: attr2.type },
      });
    }
    const objectType = {
      apiName: objectApiName,
      displayName: objectDisplayName.trim() || objectApiName,
      pluralDisplayName: `${objectDisplayName.trim() || objectApiName} 列表`,
      status: "active",
      primaryKey: "id",
      titleKey: attr1.name,
      properties,
    };
    spec.objectTypes = [...existing.filter((item) => (item as { apiName?: string }).apiName !== objectType.apiName), objectType];
    pack.spec = spec;
    const putResponse = await callBackend(`v1/projects/${created.id}/ontology/draft`, {
      method: "PUT",
      body: pack,
      ifMatch: String(draft.revision),
    });
    setBusy(false);
    if (!putResponse.ok) {
      setError(`保存对象类型失败（${errorCode(putResponse.payload)}）`);
      return;
    }
    setStep(4);
  }

  function skipToStep(target: number) {
    setError(null);
    setStep(target);
  }

  if (needsLogin) {
    return (
      <p className="text-sm text-ink/60">
        请先{" "}
        <Link className="font-medium text-accent hover:underline" href="/login?next=/onboarding">
          登录
        </Link>{" "}
        或{" "}
        <Link className="font-medium text-accent hover:underline" href="/register">
          注册
        </Link>{" "}
        以开始 onboarding。
      </p>
    );
  }

  if (loading) {
    return <p className="text-sm text-ink/50">正在加载会话…</p>;
  }

  return (
    <div className="flex flex-col gap-6">
      <ol className="flex gap-2 text-xs font-medium">
        {[1, 2, 3, 4].map((index) => (
          <li
            key={index}
            className={`rounded-full px-3 py-1 ${
              index === step ? "bg-ink text-white" : "bg-ink/5 text-ink/50"
            }`}
          >
            {index}. {stepLabel(index)}
          </li>
        ))}
      </ol>

      {error ? <p className={errorClass}>{error}</p> : null}

      {step === 1 ? (
        <section className="flex flex-col gap-4">
          <p className="text-sm leading-6 text-ink/60">
            组织已创建：slug <code className="rounded bg-ink/5 px-1">{tenant?.slug ?? "—"}</code>。
            可以在这里调整组织名称，然后继续。
          </p>
          <label className={labelClass}>
            组织名称
            <input
              className={inputClass}
              value={tenantName}
              onChange={(event) => setTenantName(event.target.value)}
            />
          </label>
          <div className="flex gap-2">
            <button type="button" className={buttonClass} disabled={busy} onClick={renameTenant}>
              {busy ? "保存中…" : "保存并继续"}
            </button>
            <button
              type="button"
              className="rounded-lg border border-ink/15 px-4 py-2 text-sm font-medium text-ink/70 hover:bg-ink/5"
              onClick={() => skipToStep(2)}
            >
              跳过改名
            </button>
          </div>
        </section>
      ) : null}

      {step === 2 ? (
        <section className="flex flex-col gap-4">
          {projects.length > 0 ? (
            <div className="rounded-lg border border-ink/10 bg-ink/5 px-3 py-2 text-xs leading-5 text-ink/60">
              已有 {projects.length} 个项目：
              {projects.map((project) => (
                <Link
                  key={project.id}
                  className="ml-2 underline hover:text-ink"
                  href={`/w/${tenantSlug}/${project.slug}`}
                >
                  {project.name}
                </Link>
              ))}
            </div>
          ) : null}
          <label className={labelClass}>
            项目名称
            <input
              className={inputClass}
              value={projectName}
              onChange={(event) => {
                setProjectName(event.target.value);
                setProjectSlug(slugify(event.target.value));
              }}
              placeholder="例如：manufacturing-demo"
            />
          </label>
          <label className={labelClass}>
            项目标识（slug）
            <input
              required
              className={inputClass}
              value={projectSlug}
              onChange={(event) => setProjectSlug(slugify(event.target.value))}
            />
          </label>
          <label className={labelClass}>
            起始模板
            <select
              className={inputClass}
              value={template}
              onChange={(event) => setTemplate(event.target.value)}
            >
              {TEMPLATES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <div className="flex gap-2">
            <button
              type="button"
              className={buttonClass}
              disabled={busy || !projectSlug}
              onClick={createProject}
            >
              {busy ? "创建中…" : "创建项目"}
            </button>
            {projects.length > 0 ? (
              <button
                type="button"
                className="rounded-lg border border-ink/15 px-4 py-2 text-sm font-medium text-ink/70 hover:bg-ink/5"
                onClick={() => {
                  setCreated(projects[0]);
                  skipToStep(4);
                }}
              >
                使用现有项目，进入工作台
              </button>
            ) : null}
          </div>
        </section>
      ) : null}

      {step === 3 && created ? (
        <section className="flex flex-col gap-4">
          <p className="text-sm leading-6 text-ink/60">
            在项目 <code className="rounded bg-ink/5 px-1">{created.slug}</code>{" "}
            中创建第一个对象类型。系统会自动补充 <code>id</code> 主键属性。
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className={labelClass}>
              apiName（英文标识）
              <input
                className={inputClass}
                value={objectApiName}
                onChange={(event) => setObjectApiName(event.target.value.replace(/[^A-Za-z0-9_]/g, ""))}
                placeholder="Device"
              />
            </label>
            <label className={labelClass}>
              显示名称
              <input
                className={inputClass}
                value={objectDisplayName}
                onChange={(event) => setObjectDisplayName(event.target.value)}
                placeholder="设备"
              />
            </label>
          </div>
          <p className="text-xs font-semibold text-ink/70">属性（至少一个）</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className={labelClass}>
              属性 1 名称
              <input
                className={inputClass}
                value={attr1.name}
                onChange={(event) => setAttr1({ ...attr1, name: event.target.value.replace(/[^A-Za-z0-9_]/g, "") })}
              />
            </label>
            <label className={labelClass}>
              属性 1 类型
              <select
                className={inputClass}
                value={attr1.type}
                onChange={(event) => setAttr1({ ...attr1, type: event.target.value })}
              >
                {DATA_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
            </label>
            <label className={labelClass}>
              属性 2 名称（可选）
              <input
                className={inputClass}
                value={attr2.name}
                onChange={(event) => setAttr2({ ...attr2, name: event.target.value.replace(/[^A-Za-z0-9_]/g, "") })}
              />
            </label>
            <label className={labelClass}>
              属性 2 类型
              <select
                className={inputClass}
                value={attr2.type}
                onChange={(event) => setAttr2({ ...attr2, type: event.target.value })}
              >
                {DATA_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className={buttonClass}
              disabled={busy || !objectApiName || !attr1.name}
              onClick={createObjectType}
            >
              {busy ? "保存中…" : "创建对象类型"}
            </button>
            <button
              type="button"
              className="rounded-lg border border-ink/15 px-4 py-2 text-sm font-medium text-ink/70 hover:bg-ink/5"
              onClick={() => skipToStep(4)}
            >
              跳过
            </button>
          </div>
        </section>
      ) : null}

      {step === 4 && workspaceBase ? (
        <section className="flex flex-col gap-3 text-sm leading-6 text-ink/70">
          <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">
            Onboarding 完成！接下来可以：
          </p>
          <Link className="font-medium text-accent hover:underline" href={`${workspaceBase}/ontology/objects`}>
            → 去导入 / 录入数据
          </Link>
          <Link className="font-medium text-accent hover:underline" href={`${workspaceBase}/ontology/actions`}>
            → 去创建动作
          </Link>
          <Link className="font-medium text-accent hover:underline" href={`${workspaceBase}/ontology/integrations`}>
            → 查看 MCP 配置
          </Link>
          <Link className="text-xs text-ink/50 hover:text-ink" href={`${workspaceBase}/ontology`}>
            打开本体概览
          </Link>
        </section>
      ) : null}
    </div>
  );
}
