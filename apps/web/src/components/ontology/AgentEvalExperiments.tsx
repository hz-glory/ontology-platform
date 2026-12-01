"use client";

import { useCallback, useEffect, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";

type Experiment = {
  id: string;
  name: string;
  suite: string;
  ontologyVersion: number | null;
  modelConfig: Record<string, unknown>;
  status: string;
  summary: { total: number; passed: number; failed: number; ok: boolean };
  baselineId: string | null;
  createdAt: string;
};

type Comparison = {
  changes: Array<{
    caseId: string;
    change: "added" | "removed" | "fixed" | "regressed";
  }>;
  summary: {
    baselinePassed: number | null;
    targetPassed: number | null;
    fixed: number;
    regressed: number;
  };
};

export function AgentEvalExperiments({ projectId }: { projectId: string }) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/agent/eval/experiments`;
  const [items, setItems] = useState<Experiment[]>([]);
  const [name, setName] = useState("");
  const [baseline, setBaseline] = useState<string>("");
  const [compareId, setCompareId] = useState<string>("");
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await fetch(base, { cache: "no-store" });
      if (!response.ok) throw new Error(`实验列表失败（HTTP ${response.status}）`);
      const payload = (await response.json()) as { items: Experiment[] };
      setItems(payload.items ?? []);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "实验列表失败");
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(base, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          suite: "retail-supply-chain",
          name: name.trim() || undefined,
          baselineId: baseline || undefined,
        }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `运行失败（HTTP ${response.status}）`);
      }
      setName("");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "运行实验失败");
    } finally {
      setBusy(false);
    }
  }

  async function compare() {
    if (!compareId || !baseline) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `${base}/${encodeURIComponent(compareId)}/compare`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ baselineId: baseline }),
        },
      );
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `对比失败（HTTP ${response.status}）`);
      }
      setComparison((await response.json()) as Comparison);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "对比失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold">实验历史与跨版本对比</h3>
          <p className="mt-1 text-xs text-ink/45">
            每次运行保存本体版本与模型配置快照、逐用例结果，可指定基线后对比回归与修复。
          </p>
        </div>
        <Badge>{items.length} 次实验</Badge>
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-ink/60">
          实验名称
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：v2 提示词调整"
            className="w-56 rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-ink/60">
          基线
          <select
            value={baseline}
            onChange={(event) => setBaseline(event.target.value)}
            className="rounded-lg border border-ink/15 px-3 py-2 text-sm"
          >
            <option value="">不设基线</option>
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} · {item.summary.passed}/{item.summary.total}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={busy}
          onClick={() => void run()}
          className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
        >
          运行实验
        </button>
      </div>

      {error ? (
        <p className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </p>
      ) : null}

      <div className="mt-4 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="text-ink/45">
            <tr>
              <th className="py-2">实验</th>
              <th className="py-2">本体</th>
              <th className="py-2">结果</th>
              <th className="py-2">对比</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink/5">
            {items.map((item) => (
              <tr key={item.id}>
                <td className="py-2">
                  <p className="font-semibold">{item.name}</p>
                  <p className="font-mono text-[10px] text-ink/35">{item.id}</p>
                </td>
                <td className="py-2">v{item.ontologyVersion ?? "—"}</td>
                <td className="py-2">
                  <Badge tone={item.summary.ok ? "success" : "danger"}>
                    {item.summary.passed}/{item.summary.total}
                  </Badge>
                </td>
                <td className="py-2">
                  <button
                    type="button"
                    disabled={busy || !baseline || baseline === item.id}
                    onClick={() => {
                      setCompareId(item.id);
                      void compare();
                    }}
                    className="text-accent disabled:text-ink/30"
                  >
                    与基线对比
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {comparison ? (
        <div className="mt-4 rounded-xl border border-ink/10 bg-paper/50 p-3">
          <p className="text-xs font-semibold">
            修复 {comparison.summary.fixed} · 回归 {comparison.summary.regressed}
          </p>
          <ul className="mt-2 space-y-1">
            {comparison.changes.map((change, index) => (
              <li key={index} className="text-[11px] text-ink/60">
                {change.caseId} · {change.change}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Panel>
  );
}
