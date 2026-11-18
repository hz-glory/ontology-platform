"use client";

import { useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { SettingsProject, SupportGrant } from "@/lib/settings";

const SCOPES = [
  { value: "project:read", label: "项目只读", hint: "浏览本体与数据" },
  { value: "ontology:write_draft", label: "本体草稿", hint: "修改未发布的 draft（不能发布）" },
  { value: "data:import", label: "数据导入", hint: "CSV 导入预览与建任务" },
  { value: "actions:execute", label: "执行动作", hint: "执行/补偿已授权动作" },
  { value: "audit:read", label: "读审计", hint: "查看租户审计流" },
] as const;

const SCOPE_LABELS: Record<string, string> = Object.fromEntries(
  SCOPES.map((scope) => [scope.value, scope.label]),
);

const statusBadge: Record<string, string> = {
  active: "bg-emerald-100 text-emerald-700",
  revoked: "bg-red-100 text-red-700",
  expired: "bg-ink/10 text-ink/60",
};

type SupportGrantsManagerProps = {
  tenantId: string;
  projects: SettingsProject[];
  grants: SupportGrant[];
};

/**
 * FDE support grant administration (PRD §5.14): create scoped, time-boxed
 * grants for external field engineers and revoke them on the spot. The
 * invite token returned for unknown emails must be handed to the FDE
 * (accept-invite binds it automatically).
 */
export function SupportGrantsManager({ tenantId, projects, grants }: SupportGrantsManagerProps) {
  const [list, setList] = useState(grants);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [projectId, setProjectId] = useState(projects[0]?.id ?? "");
  const [days, setDays] = useState(14);
  const [selected, setSelected] = useState<string[]>(["project:read", "actions:execute"]);

  async function refresh() {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/support-grants`, {
      cache: "no-store",
    });
    if (response.ok) {
      const payload = (await response.json()) as { grants: SupportGrant[] };
      setList(payload.grants);
    }
  }

  function toggleScope(value: string) {
    setSelected((current) =>
      current.includes(value) ? current.filter((item) => item !== value) : [...current, value],
    );
  }

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    let failure: { code: string; message: string } | null = null;
    let inviteToken: string | null = null;
    try {
      const response = await fetch(`/api/backend/v1/tenants/${tenantId}/support-grants`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: email.trim(),
          scopes: selected,
          days,
          projectId,
        }),
      });
      if (!response.ok) {
        let code = "HTTP_ERROR";
        let message = `请求失败（HTTP ${response.status}）`;
        try {
          const payload = (await response.json()) as { error?: { code?: string; message?: string } };
          if (payload.error?.code) {
            code = payload.error.code;
            message = payload.error.message ?? message;
          }
        } catch {
          // keep defaults
        }
        failure = { code, message };
      } else {
        const payload = (await response.json()) as SupportGrant;
        inviteToken = payload.inviteToken;
      }
    } catch {
      failure = { code: "NETWORK_ERROR", message: "网络错误" };
    }
    setBusy(false);
    if (failure !== null) {
      setError(`创建失败：${failure.message}（${failure.code}）`);
      return;
    }
    setNotice(
      inviteToken
        ? `授权已创建。该邮箱还没有账号：已发出 viewer 邀请，请把下面的邀请令牌交给工程师（接受邀请后自动绑定授权）：${inviteToken}`
        : "授权已创建。工程师已有账号，授权在下次登录后生效。",
    );
    setEmail("");
    await refresh();
  }

  async function revoke(grant: SupportGrant) {
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPost(`v1/tenants/${tenantId}/support-grants/${grant.id}/revoke`, {});
    setBusy(false);
    if (!result.ok) {
      setError(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      await refresh();
      return;
    }
    setNotice(`授权已撤销：${grant.email} 的会话已全部失效。`);
    await refresh();
  }

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <div>
          <h2 className="text-sm font-semibold">创建支持授权</h2>
          <p className="mt-1 text-xs text-ink/50">
            为外部实施工程师（FDE）开一个限时、限权的项目访问。授权身份
            <span className="font-mono"> fde_support </span>
            只能做勾选范围内的事，所有操作带 <span className="font-mono">grantId</span> 记入审计；
            撤销或到期后其会话立即失效。
          </p>
        </div>
        <form onSubmit={create} className="flex flex-col gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="block text-xs font-semibold text-ink/70">
              工程师邮箱
              <input
                type="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="fde@partner.example"
                className="mt-1 block w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block text-xs font-semibold text-ink/70">
              项目
              <select
                value={projectId}
                onChange={(event) => setProjectId(event.target.value)}
                className="mt-1 block w-56 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent"
              >
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs font-semibold text-ink/70">
              有效天数（≤30）
              <input
                type="number"
                min={1}
                max={30}
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
                className="mt-1 block w-28 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
          </div>
          <fieldset className="flex flex-wrap gap-2">
            <legend className="mb-1 text-xs font-semibold text-ink/70">授权范围</legend>
            {SCOPES.map((scope) => (
              <label
                key={scope.value}
                className={`flex cursor-pointer items-start gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                  selected.includes(scope.value)
                    ? "border-accent bg-accent/10"
                    : "border-ink/10 bg-white hover:border-ink/25"
                }`}
              >
                <input
                  type="checkbox"
                  checked={selected.includes(scope.value)}
                  onChange={() => toggleScope(scope.value)}
                  className="mt-0.5"
                />
                <span>
                  <span className="block font-semibold">{scope.label}</span>
                  <span className="block text-ink/45">{scope.hint}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <div>
            <button
              type="submit"
              disabled={busy || selected.length === 0 || !projectId}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
            >
              创建授权
            </button>
          </div>
        </form>
        {notice ? (
          <p className="break-all rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">
            {notice}
          </p>
        ) : null}
        {error ? (
          <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">
            {error}
          </p>
        ) : null}
      </section>

      <section className="flex flex-col gap-3 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">授权记录</h2>
        <ul className="flex flex-col divide-y divide-ink/5">
          {list.map((grant) => (
            <li key={grant.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
              <div className="min-w-56">
                <div className="font-medium">{grant.email}</div>
                <div className="text-xs text-ink/50">
                  项目 {projects.find((project) => project.id === grant.projectId)?.name ?? grant.projectId}
                  {" · 创建 "}
                  {new Date(grant.createdAt).toLocaleDateString()}
                </div>
              </div>
              <div className="text-xs text-ink/60">
                {grant.scopes.map((scope) => SCOPE_LABELS[scope] ?? scope).join(" · ")}
              </div>
              <div className="text-xs text-ink/50">
                到期 {new Date(grant.expiresAt).toLocaleDateString()}
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  statusBadge[grant.status] ?? "bg-ink/10 text-ink/60"
                }`}
              >
                {grant.status}
              </span>
              {grant.status === "active" ? (
                <button
                  type="button"
                  onClick={() => revoke(grant)}
                  disabled={busy}
                  className="ml-auto rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                >
                  撤销
                </button>
              ) : (
                <span className="ml-auto text-xs text-ink/40">—</span>
              )}
            </li>
          ))}
          {list.length === 0 ? (
            <li className="py-3 text-sm text-ink/50">还没有支持授权。</li>
          ) : null}
        </ul>
      </section>
    </div>
  );
}
