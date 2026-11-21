"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import { useMemo, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";
import { apiDelete } from "@/components/settings/settings-client";
import { formatDateTime } from "@/lib/format";
import type { ApiKey, SettingsProject } from "@/lib/settings";

const SCOPES = [
  {
    value: "read",
    label: "read · 只读",
    hint: "对象/关系/审计读取，等同 viewer。",
  },
  {
    value: "write",
    label: "write · 读写",
    hint: "对象写入 + 发起动作，等同 operator（含 read）。",
  },
  {
    value: "data:write",
    label: "data:write · 数据录入",
    hint: "仅对象创建/更新（Agent 录数据），不能执行动作。",
  },
] as const;

const TOOL_PRESETS: Record<string, string> = {
  query_objects: '{\n  "objectType": "Supplier",\n  "limit": 5\n}',
  list_object_types: "{}",
  describe_object_type: '{\n  "objectType": "Supplier"\n}',
  get_object: '{\n  "objectType": "Supplier",\n  "primaryKey": "SUP-0001"\n}',
  list_links: '{\n  "objectType": "Supplier",\n  "primaryKey": "SUP-0001"\n}',
};

const inputClass =
  "w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20";
const buttonClass =
  "rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/90 disabled:cursor-not-allowed disabled:opacity-40";
const secondaryButtonClass =
  "rounded-lg border border-ink/15 bg-white px-3 py-2 text-xs font-semibold text-ink transition hover:bg-ink/5 disabled:opacity-40";

type DeveloperConsoleProps = {
  tenantId: string;
  apiBase: string;
  mcpUrl: string;
  llmsUrl: string;
  docsUrl: string;
  openapiUrl: string;
  projects: SettingsProject[];
  apiKeys: ApiKey[];
  canManage: boolean;
};

function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    return navigator.clipboard.writeText(text);
  }
  return Promise.reject(new Error("clipboard unavailable"));
}

export function DeveloperConsole({
  tenantId,
  apiBase,
  mcpUrl,
  llmsUrl,
  docsUrl,
  openapiUrl,
  projects,
  apiKeys,
  canManage,
}: DeveloperConsoleProps) {
  const timezone = useTimezone();
  const [keys, setKeys] = useState(apiKeys);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [expiryDays, setExpiryDays] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [createdName, setCreatedName] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const [projectId, setProjectId] = useState(projects[0]?.id ?? "");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [tool, setTool] = useState("query_objects");
  const [args, setArgs] = useState(TOOL_PRESETS.query_objects);
  const [benchBusy, setBenchBusy] = useState(false);
  const [benchResult, setBenchResult] = useState<string | null>(null);
  const [benchError, setBenchError] = useState<string | null>(null);
  const [benchMs, setBenchMs] = useState<number | null>(null);

  const selectedProject = projects.find((item) => item.id === projectId);

  const mcpSnippet = useMemo(() => {
    const config = {
      mcpServers: {
        odp: {
          type: "http",
          url: mcpUrl,
          headers: {
            "X-API-Key": apiKeyInput.trim() || "<YOUR_API_KEY>",
            "X-Project-Id": projectId || "<PROJECT_ID>",
          },
        },
      },
    };
    return JSON.stringify(config, null, 2);
  }, [apiKeyInput, mcpUrl, projectId]);

  const curlSnippet = useMemo(() => {
    const project = projectId || "<PROJECT_ID>";
    return [
      `curl -s "${apiBase}/api/v1/projects/${project}/objects/Supplier?limit=5" \\`,
      `  -H "X-API-Key: ${apiKeyInput.trim() || "<YOUR_API_KEY>"}"`,
    ].join("\n");
  }, [apiBase, apiKeyInput, projectId]);

  async function markCopied(label: string, text: string) {
    try {
      await copyText(text);
      setCopied(label);
      window.setTimeout(() => setCopied(null), 2000);
    } catch {
      setError("复制失败：浏览器未授权剪贴板，请手动选择文本。");
    }
  }

  async function refreshKeys() {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/api-keys`, {
      cache: "no-store",
    });
    if (response.ok) {
      setKeys((await response.json()) as ApiKey[]);
    }
  }

  function toggleScope(value: string) {
    setScopes((current) =>
      current.includes(value) ? current.filter((item) => item !== value) : [...current, value],
    );
  }

  async function createKey(event: React.FormEvent) {
    event.preventDefault();
    if (scopes.length === 0) {
      setError("至少选择一个作用域。");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    setCreatedKey(null);
    setCreatedName(null);
    const days = Number.parseInt(expiryDays, 10);
    const expiresAt =
      Number.isFinite(days) && days > 0
        ? new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString()
        : null;
    try {
      const response = await fetch(`/api/backend/v1/tenants/${tenantId}/api-keys`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), scopes, expiresAt }),
      });
      if (!response.ok) {
        let message = `请求失败（HTTP ${response.status}）`;
        let code = "HTTP_ERROR";
        try {
          const payload = (await response.json()) as {
            error?: { code?: string; message?: string };
          };
          if (payload.error?.message) {
            message = payload.error.message;
          }
          if (payload.error?.code) {
            code = payload.error.code;
          }
        } catch {
          // keep defaults
        }
        setError(`创建失败：${message}（${code}）`);
        setBusy(false);
        return;
      }
      const payload = (await response.json()) as ApiKey & { key: string };
      setCreatedKey(payload.key);
      setCreatedName(payload.name);
      setApiKeyInput(payload.key);
      setName("");
      setExpiryDays("");
      setNotice(`已创建 ${payload.name}。密钥只显示这一次，请立即复制保存。`);
      await refreshKeys();
    } catch {
      setError("创建失败：网络错误。");
    }
    setBusy(false);
  }

  async function revokeKey(key: ApiKey) {
    if (!window.confirm(`撤销 ${key.name}？撤销后所有使用该密钥的请求会立即失败。`)) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiDelete(`v1/tenants/${tenantId}/api-keys/${key.id}`);
    if (!result.ok) {
      setError(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      setBusy(false);
      await refreshKeys();
      return;
    }
    setNotice(`已撤销 ${key.name}，后续请求立即返回 401。`);
    if (createdKey && key.keyPrefix.startsWith(createdKey.slice(0, key.keyPrefix.length))) {
      setCreatedKey(null);
    }
    await refreshKeys();
    setBusy(false);
  }

  async function runTool(event: React.FormEvent) {
    event.preventDefault();
    setBenchBusy(true);
    setBenchError(null);
    setBenchResult(null);
    setBenchMs(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(args || "{}");
    } catch {
      setBenchError("参数不是合法 JSON。");
      setBenchBusy(false);
      return;
    }
    if (!projectId) {
      setBenchError("请选择项目。");
      setBenchBusy(false);
      return;
    }
    const started = performance.now();
    try {
      const response = await fetch("/api/mcp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId,
          apiKey: apiKeyInput.trim() || undefined,
          payload: {
            jsonrpc: "2.0",
            id: 1,
            method: "tools/call",
            params: { name: tool, arguments: parsed },
          },
        }),
      });
      const payload = (await response.json()) as {
        error?: { code?: string; message?: string };
        result?: unknown;
      };
      setBenchMs(Math.round(performance.now() - started));
      if (!response.ok) {
        setBenchError(
          `${payload.error?.code ?? `HTTP_${response.status}`}: ${
            payload.error?.message ?? "MCP 请求失败"
          }`,
        );
      } else {
        setBenchResult(JSON.stringify(payload, null, 2));
      }
    } catch {
      setBenchError("MCP 请求失败：网络错误。");
    }
    setBenchBusy(false);
  }

  return (
    <div className="flex flex-col gap-6">
      <Panel>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">API Key</h2>
            <p className="mt-1 text-sm text-ink/55">
              租户级程序化凭证。密钥只存哈希，明文仅在创建时显示一次；撤销即时生效。
            </p>
          </div>
          <Badge tone={keys.some((key) => key.status === "active") ? "success" : "neutral"}>
            {keys.filter((key) => key.status === "active").length} 个有效密钥
          </Badge>
        </div>

        {!canManage ? (
          <p className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-2 text-sm text-amber-800">
            只有租户 owner / admin 可以创建或撤销 API Key。你仍然可以使用下方测试台和配置片段。
          </p>
        ) : (
          <form onSubmit={createKey} className="mt-5 grid gap-4 lg:grid-cols-[1.1fr_1.4fr_0.5fr_auto] lg:items-end">
            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                名称
              </span>
              <input
                className={inputClass}
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="erp-sync / agent-data-entry"
                required
                maxLength={120}
              />
            </label>

            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                作用域
              </span>
              <div className="flex flex-wrap gap-3 rounded-lg border border-ink/10 bg-white px-3 py-2">
                {SCOPES.map((scope) => (
                  <label key={scope.value} className="flex items-center gap-1.5 text-xs" title={scope.hint}>
                    <input
                      type="checkbox"
                      checked={scopes.includes(scope.value)}
                      onChange={() => toggleScope(scope.value)}
                    />
                    <span className="font-mono">{scope.value}</span>
                  </label>
                ))}
              </div>
            </div>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                有效期（天）
              </span>
              <input
                className={inputClass}
                type="number"
                min={1}
                max={3650}
                value={expiryDays}
                onChange={(event) => setExpiryDays(event.target.value)}
                placeholder="留空=永久"
              />
            </label>

            <button type="submit" className={buttonClass} disabled={busy || !name.trim()}>
              {busy ? "处理中…" : "创建密钥"}
            </button>
          </form>
        )}

        <p className="mt-3 text-xs text-ink/45">
          {SCOPES.map((scope) => `${scope.value}：${scope.hint}`).join(" ")}
        </p>

        {error ? (
          <p className="mt-4 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 font-mono text-xs text-rose-700">
            {error}
          </p>
        ) : null}
        {notice ? (
          <p className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800">
            {notice}
          </p>
        ) : null}

        {createdKey ? (
          <div className="mt-4 rounded-xl border border-amber-300 bg-amber-50/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm font-semibold text-amber-900">
                {createdName} 的密钥（只显示这一次）
              </p>
              <button
                type="button"
                className={secondaryButtonClass}
                onClick={() => markCopied("secret", createdKey)}
              >
                {copied === "secret" ? "已复制" : "复制密钥"}
              </button>
            </div>
            <pre className="mt-2 overflow-x-auto rounded-lg bg-white/80 px-3 py-2 font-mono text-xs text-amber-900">
              {createdKey}
            </pre>
            <p className="mt-2 text-xs text-amber-800/80">
              关闭或刷新页面后无法再次查看。请存入密钥管理器，不要提交到代码仓库。
            </p>
          </div>
        ) : null}

        {keys.length > 0 ? (
          <div className="mt-5 overflow-x-auto">
            <table className="w-full min-w-[46rem] text-sm">
              <thead>
                <tr className="border-b border-ink/10 text-left text-xs uppercase tracking-[0.14em] text-ink/40">
                  <th className="pb-2 pr-3 font-medium">名称</th>
                  <th className="pb-2 pr-3 font-medium">前缀</th>
                  <th className="pb-2 pr-3 font-medium">作用域</th>
                  <th className="pb-2 pr-3 font-medium">状态</th>
                  <th className="pb-2 pr-3 font-medium">最近使用</th>
                  <th className="pb-2 pr-3 font-medium">创建</th>
                  <th className="pb-2 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {keys.map((key) => (
                  <tr key={key.id} className="border-b border-ink/5 last:border-0">
                    <td className="py-3 pr-3 font-medium">{key.name}</td>
                    <td className="py-3 pr-3 font-mono text-xs text-ink/60">{key.keyPrefix}…</td>
                    <td className="py-3 pr-3">
                      <div className="flex flex-wrap gap-1">
                        {key.scopes.map((scope) => (
                          <span
                            key={scope}
                            className="rounded-full border border-ink/10 bg-ink/[0.03] px-2 py-0.5 font-mono text-[0.65rem] text-ink/60"
                          >
                            {scope}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="py-3 pr-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[0.7rem] font-semibold ${
                          key.status === "active"
                            ? "bg-emerald-100 text-emerald-700"
                            : "bg-ink/10 text-ink/55"
                        }`}
                      >
                        {key.status}
                      </span>
                    </td>
                    <td className="py-3 pr-3 text-xs text-ink/50">
                      {key.lastUsedAt ? formatDateTime(key.lastUsedAt, timezone) : "—"}
                    </td>
                    <td className="py-3 pr-3 text-xs text-ink/50">
                      {formatDateTime(key.createdAt, timezone)}
                    </td>
                    <td className="py-3">
                      {canManage && key.status === "active" ? (
                        <button
                          type="button"
                          className="text-xs font-semibold text-rose-600 hover:underline disabled:opacity-40"
                          disabled={busy}
                          onClick={() => revokeKey(key)}
                        >
                          撤销
                        </button>
                      ) : (
                        <span className="text-xs text-ink/35">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-5 text-sm text-ink/50">还没有 API Key。创建一个用于 REST / MCP 集成。</p>
        )}
      </Panel>

      <section className="grid gap-6 lg:grid-cols-[1.15fr_0.85fr]">
        <Panel className="min-w-0">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold">MCP 配置</h2>
              <p className="mt-1 text-sm text-ink/55">
                选择项目后复制到 Cursor / Claude Code / 自建 Agent 的 MCP 配置。
              </p>
            </div>
            <button
              type="button"
              className={secondaryButtonClass}
              onClick={() => markCopied("mcp", mcpSnippet)}
            >
              {copied === "mcp" ? "已复制" : "复制配置"}
            </button>
          </div>

          <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                项目
              </span>
              <select
                className={inputClass}
                value={projectId}
                onChange={(event) => setProjectId(event.target.value)}
              >
                {projects.length === 0 ? <option value="">暂无项目</option> : null}
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}（{project.slug}）
                  </option>
                ))}
              </select>
            </label>
            <span className="text-xs text-ink/45">
              端点 <span className="font-mono">{mcpUrl}</span>
            </span>
          </div>

          <pre className="mt-3 overflow-x-auto rounded-xl bg-ink px-4 py-3 font-mono text-[0.72rem] leading-5 text-white/85">
            {mcpSnippet}
          </pre>
          <p className="mt-2 text-xs text-ink/45">
            密钥留空时使用占位符；在上方创建或粘贴密钥后会自动填入。项目 ID：
            <span className="ml-1 font-mono">{projectId || "—"}</span>
          </p>

          <div className="mt-5 grid gap-2 sm:grid-cols-2">
            <a
              className={secondaryButtonClass}
              href={llmsUrl}
              target="_blank"
              rel="noreferrer"
            >
              llms.txt 工具索引 ↗
            </a>
            <a
              className={secondaryButtonClass}
              href={openapiUrl}
              target="_blank"
              rel="noreferrer"
            >
              OpenAPI JSON ↗
            </a>
            <a
              className={secondaryButtonClass}
              href={docsUrl}
              target="_blank"
              rel="noreferrer"
            >
              Swagger UI ↗
            </a>
            {selectedProject ? (
              <>
                <a
                  className={secondaryButtonClass}
                  href={`/api/backend/v1/projects/${selectedProject.id}/ontology/export?format=yaml`}
                >
                  导出本体 YAML ↓
                </a>
                <a
                  className={secondaryButtonClass}
                  href={`/api/backend/v1/projects/${selectedProject.id}/ontology/export?format=json`}
                >
                  导出本体 JSON ↓
                </a>
              </>
            ) : null}
          </div>
        </Panel>

        <Panel className="min-w-0">
          <h2 className="text-lg font-semibold">REST 快速开始</h2>
          <p className="mt-1 text-sm text-ink/55">
            把密钥放进 <span className="font-mono">X-API-Key</span> 头即可。响应与 Web 端一致。
          </p>
          <pre className="mt-4 overflow-x-auto rounded-xl bg-ink px-4 py-3 font-mono text-[0.72rem] leading-5 text-white/85">
            {curlSnippet}
          </pre>
          <button
            type="button"
            className={`${secondaryButtonClass} mt-3`}
            onClick={() => markCopied("curl", curlSnippet)}
          >
            {copied === "curl" ? "已复制" : "复制 curl"}
          </button>
          <div className="mt-5 space-y-2 text-sm text-ink/60">
            <p>1. 创建密钥并立即复制明文。</p>
            <p>2. 选择项目，复制 MCP 配置或 curl。</p>
            <p>3. 在下方测试台调用 query_objects 验证权限。</p>
            <p>4. 撤销密钥后，下一次调用立即 401。</p>
          </div>
        </Panel>
      </section>

      <Panel>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">工具测试台</h2>
            <p className="mt-1 text-sm text-ink/55">
              通过同一 MCP 端点调用工具。粘贴 API Key 可验证作用域与撤销；留空则使用当前登录会话（dev 模式为开发身份）。
            </p>
          </div>
          <Badge tone="accent">JSON-RPC tools/call</Badge>
        </div>

        <form onSubmit={runTool} className="mt-4 grid gap-4 lg:grid-cols-[1fr_1fr]">
          <div className="min-w-0 space-y-3">
            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                API Key（可选）
              </span>
              <input
                className={`${inputClass} font-mono`}
                value={apiKeyInput}
                onChange={(event) => setApiKeyInput(event.target.value)}
                placeholder="odp_..."
                autoComplete="off"
                spellCheck={false}
              />
            </label>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1.5 text-sm">
                <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                  项目
                </span>
                <select
                  className={inputClass}
                  value={projectId}
                  onChange={(event) => setProjectId(event.target.value)}
                >
                  {projects.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1.5 text-sm">
                <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                  工具
                </span>
                <select
                  className={inputClass}
                  value={tool}
                  onChange={(event) => {
                    setTool(event.target.value);
                    setArgs(TOOL_PRESETS[event.target.value] ?? "{}");
                  }}
                >
                  {Object.keys(TOOL_PRESETS).map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <label className="flex flex-col gap-1.5 text-sm">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                参数（JSON）
              </span>
              <textarea
                className={`${inputClass} min-h-[8rem] font-mono text-xs`}
                value={args}
                onChange={(event) => setArgs(event.target.value)}
                spellCheck={false}
              />
            </label>

            <button type="submit" className={buttonClass} disabled={benchBusy || !projectId}>
              {benchBusy ? "调用中…" : "调用工具"}
            </button>
          </div>

          <div className="flex min-h-[16rem] min-w-0 flex-col rounded-xl border border-ink/10 bg-ink/[0.02] p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
                响应
              </span>
              {benchMs !== null ? (
                <span className="font-mono text-[0.7rem] text-ink/45">{benchMs} ms</span>
              ) : null}
            </div>
            {benchError ? (
              <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 font-mono text-xs text-rose-700">
                {benchError}
              </p>
            ) : benchResult ? (
              <pre className="mt-3 max-h-[24rem] min-w-0 max-w-full flex-1 overflow-auto rounded-lg bg-white px-3 py-2 font-mono text-[0.7rem] leading-5 text-ink/75">
                {benchResult}
              </pre>
            ) : (
              <p className="mt-3 text-sm text-ink/45">
                还没有调用。先选择工具并点击「调用工具」；结果会显示在这里。
              </p>
            )}
          </div>
        </form>
      </Panel>
    </div>
  );
}