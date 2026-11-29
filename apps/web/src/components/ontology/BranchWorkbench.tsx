"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { Badge, Panel } from "@/components/ontology/ui";

type Branch = {
  id: string;
  name: string;
  slug: string;
  baseVersion: number;
  revision: number;
  status: "active" | "merged" | "discarded";
  mergedVersion: number | null;
  createdBy: string;
  updatedBy: string;
  counts: Record<string, number>;
};

type MergePlan = {
  strategy: string;
  canMerge: boolean;
  conflicts: Array<{
    collection: string;
    apiName: string;
    path: string;
    location: string;
    branchChange: { changeType: string; after?: unknown; before?: unknown };
    mainChange: { changeType: string; after?: unknown; before?: unknown };
  }>;
  branchDiff: { summary: { added: number; removed: number; changed: number; total: number } };
  mainDiff: { summary: { added: number; removed: number; changed: number; total: number } };
  branchRevision: number;
  mainRevision: number;
};

type BranchWorkbenchProps = {
  projectId: string;
  basePath: string;
  mainRevision: number;
  mainVersion: number;
  initialBranch?: string | null;
};

const STRATEGY_LABELS: Record<string, string> = {
  safe: "安全（有冲突则拒绝）",
  "branch-wins": "分支优先（冲突以分支为准）",
  "main-wins": "主线优先（冲突以主线为准）",
};

export function BranchWorkbench({
  projectId,
  basePath,
  mainRevision,
  mainVersion,
  initialBranch = null,
}: BranchWorkbenchProps) {
  const router = useRouter();
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/ontology/branches`;

  const [branches, setBranches] = useState<Branch[]>([]);
  const [selected, setSelected] = useState<string | null>(initialBranch);
  const [plan, setPlan] = useState<MergePlan | null>(null);
  const [name, setName] = useState("");
  const [strategy, setStrategy] = useState("safe");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(base, { cache: "no-store" });
      if (!response.ok) throw new Error(`分支列表读取失败（HTTP ${response.status}）`);
      const payload = (await response.json()) as { items: Branch[] };
      setBranches(payload.items ?? []);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "分支列表读取失败");
    } finally {
      setBusy(false);
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  const loadPlan = useCallback(
    async (branchId: string, selectedStrategy: string) => {
      setError(null);
      try {
        const response = await fetch(
          `${base}/${encodeURIComponent(branchId)}/merge-plan?strategy=${encodeURIComponent(selectedStrategy)}`,
          { cache: "no-store" },
        );
        if (!response.ok) {
          const payload = (await response.json().catch(() => null)) as {
            error?: { code?: string; message?: string };
          } | null;
          throw new Error(payload?.error?.message ?? `合并计划失败（HTTP ${response.status}）`);
        }
        setPlan((await response.json()) as MergePlan);
      } catch (cause) {
        setPlan(null);
        setError(cause instanceof Error ? cause.message : "合并计划失败");
      }
    },
    [base],
  );

  useEffect(() => {
    if (selected) void loadPlan(selected, strategy);
  }, [selected, strategy, loadPlan]);

  async function createBranch(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const response = await fetch(base, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim() }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `创建失败（HTTP ${response.status}）`);
      }
      const branch = (await response.json()) as Branch;
      setName("");
      setSelected(branch.id);
      setMessage(`已创建分支「${branch.name}」，基于 v${branch.baseVersion}。`);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "创建分支失败");
    } finally {
      setBusy(false);
    }
  }

  async function mergeBranch() {
    if (!selected || !plan) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const response = await fetch(
        `${base}/${encodeURIComponent(selected)}/merge`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "If-Match": String(plan.mainRevision || mainRevision),
          },
          body: JSON.stringify({ strategy }),
        },
      );
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { code?: string; message?: string; details?: Array<{ location?: string }> };
        } | null;
        const details = payload?.error?.details?.map((item) => item.location).filter(Boolean);
        throw new Error(
          `${payload?.error?.message ?? `合并失败（HTTP ${response.status}）`}${details?.length ? `：${details.join(", ")}` : ""}`,
        );
      }
      setMessage(`合并完成，主线 draft 已更新（revision ${response.headers.get("etag") ?? "?"}）。`);
      await load();
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "合并失败");
    } finally {
      setBusy(false);
    }
  }

  async function discardBranch() {
    if (!selected || !window.confirm("确认丢弃该分支？其 draft 将无法恢复。")) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`${base}/${encodeURIComponent(selected)}`, {
        method: "DELETE",
      });
      if (!response.ok && response.status !== 204) {
        throw new Error(`丢弃失败（HTTP ${response.status}）`);
      }
      setSelected(null);
      setPlan(null);
      setMessage("分支已丢弃。");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "丢弃分支失败");
    } finally {
      setBusy(false);
    }
  }

  const current = branches.find((branch) => branch.id === selected) ?? null;

  return (
    <div className="space-y-6">
      <Panel>
        <h3 className="text-base font-semibold">新建工作分支</h3>
        <p className="mt-1 text-xs text-ink/45">
          分支从最新已发布版本复制一份完整本体；主 draft 保持独立。分支 draft 可在 YAML 编辑器中以配置方式修改。
        </p>
        <form onSubmit={createBranch} className="mt-4 flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-ink/60">
            分支名称
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：supplier-risk-v2"
              className="w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm"
            />
          </label>
          <button
            type="submit"
            disabled={busy || !name.trim()}
            className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            创建分支
          </button>
        </form>
      </Panel>

      {error ? (
        <p className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          <Badge tone="danger">ERROR</Badge>
          {error}
        </p>
      ) : null}
      {message ? (
        <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          {message}
        </p>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[0.85fr_1.15fr]">
        <Panel>
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-base font-semibold">分支列表</h3>
            <Badge>{branches.length}</Badge>
          </div>
          {branches.length === 0 ? (
            <p className="mt-4 text-xs text-ink/45">暂无分支。</p>
          ) : (
            <ul className="mt-4 space-y-2">
              {branches.map((branch) => (
                <li key={branch.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelected(branch.id);
                      setMessage(null);
                    }}
                    className={`w-full rounded-xl border px-3 py-3 text-left transition ${
                      selected === branch.id
                        ? "border-accent bg-accent/5"
                        : "border-ink/10 bg-white hover:bg-ink/5"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold">{branch.name}</span>
                      <Badge
                        tone={
                          branch.status === "active"
                            ? "accent"
                            : branch.status === "merged"
                              ? "success"
                              : "neutral"
                        }
                      >
                        {branch.status}
                      </Badge>
                    </div>
                    <p className="mt-1 font-mono text-[10px] text-ink/40">
                      base v{branch.baseVersion} · r{branch.revision} · {branch.slug}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel>
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold">合并分析</h3>
              <p className="mt-1 text-xs text-ink/45">
                主线 draft v{mainVersion} / r{mainRevision}（增量编辑请用 YAML 编辑器）
              </p>
            </div>
            {current ? <Badge tone="accent">{current.name}</Badge> : null}
          </div>

          {!current ? (
            <p className="mt-4 text-xs text-ink/45">先在左侧选择一个分支。</p>
          ) : (
            <div className="mt-4 space-y-4">
              <label className="flex flex-col gap-1 text-xs text-ink/60">
                冲突策略
                <select
                  value={strategy}
                  onChange={(event) => setStrategy(event.target.value)}
                  className="rounded-lg border border-ink/15 px-3 py-2 text-sm"
                >
                  {Object.entries(STRATEGY_LABELS).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>

              {plan ? (
                <>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-ink/10 bg-paper/50 p-3">
                      <p className="text-xs font-semibold text-ink/60">分支相对基线</p>
                      <p className="mt-2 text-sm">
                        新增 {plan.branchDiff.summary.added} · 修改 {plan.branchDiff.summary.changed} · 删除 {plan.branchDiff.summary.removed}
                      </p>
                    </div>
                    <div className="rounded-xl border border-ink/10 bg-paper/50 p-3">
                      <p className="text-xs font-semibold text-ink/60">主线相对基线</p>
                      <p className="mt-2 text-sm">
                        新增 {plan.mainDiff.summary.added} · 修改 {plan.mainDiff.summary.changed} · 删除 {plan.mainDiff.summary.removed}
                      </p>
                    </div>
                  </div>

                  {plan.conflicts.length > 0 ? (
                    <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3">
                      <p className="text-xs font-semibold text-amber-900">
                        {plan.conflicts.length} 处冲突
                      </p>
                      <ul className="mt-2 space-y-1">
                        {plan.conflicts.map((conflict, index) => (
                          <li key={index} className="font-mono text-[10px] text-amber-900/70">
                            {conflict.location} · 分支 {conflict.branchChange.changeType} / 主线 {conflict.mainChange.changeType}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                      无冲突，可以直接合并。
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void mergeBranch()}
                      disabled={busy || plan.conflicts.length > 0}
                      className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-40"
                    >
                      合并到主 draft
                    </button>
                    <button
                      type="button"
                      onClick={() => void discardBranch()}
                      disabled={busy}
                      className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 disabled:opacity-50"
                    >
                      丢弃分支
                    </button>
                    <span className="text-[10px] text-ink/40">
                      If-Match r{plan.mainRevision}
                    </span>
                  </div>
                </>
              ) : (
                <p className="text-xs text-ink/45">正在生成合并计划…</p>
              )}
            </div>
          )}
        </Panel>
      </div>

      <Panel className="bg-ink text-white">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-white/45">
          FDE workflow
        </p>
        <h3 className="mt-2 text-base font-semibold">分支 draft 的编辑方式</h3>
        <p className="mt-2 text-xs leading-5 text-white/60">
          分支以配置方式交付：通过 API 读取分支 draft、修改 pack 后 PUT 回写（带 If-Match revision）。
          合并回主 draft 后，仍需走既有 YAML 编辑器或发布提案完成验证与发布。
        </p>
        <p className="mt-3 font-mono text-[11px] text-white/40">
          GET {base}/&#123;branchId&#125;/draft → PUT（If-Match）→ POST .../merge
        </p>
      </Panel>
    </div>
  );
}
