"use client";

import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/ontology/ui";

type Policy = {
  retentionDays: number;
  legalHold: boolean;
  configured: boolean;
  updatedBy: string;
};

type Preview = {
  expiredEvents: number;
  retentionDays: number;
  legalHold: boolean;
  configured: boolean;
  cutoff: string | null;
};

/** Owner/admin-only retention window with dry-run preview and guarded prune. */
export function AuditRetentionPanel({ tenantId }: { tenantId: string }) {
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [days, setDays] = useState(365);
  const [legalHold, setLegalHold] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const base = `/api/backend/v1/tenants/${encodeURIComponent(tenantId)}/audit-retention`;

  const load = useCallback(async () => {
    const response = await fetch(base);
    if (!response.ok) {
      return;
    }
    const data = (await response.json()) as Policy;
    setPolicy(data);
    setDays(data.retentionDays);
    setLegalHold(data.legalHold);
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  async function call(path: string, init: RequestInit) {
    setBusy(true);
    setMessage(null);
    try {
      const response = await fetch(`${base}${path}`, init);
      const data = (await response.json()) as Record<string, unknown>;
      if (!response.ok) {
        const error = data.error as { code?: string; message?: string } | undefined;
        setMessage(`${error?.code ?? "HTTP_ERROR"}: ${error?.message ?? "请求失败"}`);
        return;
      }
      if (path === "/preview" || (path === "/prune" && init.body)) {
        setPreview(data as unknown as Preview);
      }
      const result = data as { deleted?: number; skipped?: string; dryRun?: boolean };
      if (result.deleted !== undefined) {
        setMessage(
          result.dryRun
            ? `预览：将清理 ${data.expiredEvents ?? 0} 条`
            : result.skipped === "legal_hold"
              ? "法律保全已开启，未清理任何事件"
              : `已清理 ${result.deleted} 条过期事件`,
        );
      } else {
        setMessage("策略已保存，自动清理任务将在下次巡检生效");
      }
      await load();
    } finally {
      setBusy(false);
    }
  }

  const jsonHeaders = { "Content-Type": "application/json" };

  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">审计保留策略</h2>
        {policy?.configured ? (
          <Badge tone="success">已配置</Badge>
        ) : (
          <Badge tone="warning">默认 365 天（未显式配置，不会自动清理）</Badge>
        )}
      </div>
      <p className="mt-1 text-sm leading-6 text-ink/55">
        设置保留窗口后，worker 只清理窗口外且有明确策略的租户事件；append-only
        触发器仍阻止普通写入、更新与删除。法律保全开启时跳过清理。
      </p>
      <div className="mt-4 flex flex-wrap items-end gap-4">
        <label className="flex flex-col gap-1 text-xs font-semibold text-ink/60">
          保留天数（0 = 永不清理）
          <input
            type="number"
            min={0}
            max={3650}
            value={days}
            onChange={(event) => setDays(Number(event.target.value))}
            className="w-40 rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-ink/70">
          <input
            type="checkbox"
            checked={legalHold}
            onChange={(event) => setLegalHold(event.target.checked)}
            className="h-4 w-4 rounded border-ink/20"
          />
          法律保全（暂停清理）
        </label>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            call("", {
              method: "PUT",
              headers: jsonHeaders,
              body: JSON.stringify({ retentionDays: days, legalHold }),
            })
          }
          className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
        >
          保存策略
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => call("/preview", { method: "GET" })}
          className="rounded-lg border border-ink/15 bg-white px-4 py-2 text-xs font-semibold text-ink disabled:opacity-50"
        >
          预览清理
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            call("/prune", {
              method: "POST",
              headers: jsonHeaders,
              body: JSON.stringify({ dryRun: false }),
            })
          }
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 disabled:opacity-50"
        >
          立即清理
        </button>
      </div>
      {preview ? (
        <p className="mt-3 text-xs text-ink/50">
          当前窗口下约 {preview.expiredEvents} 条事件过期
          {preview.cutoff ? `（早于 ${preview.cutoff}）` : ""}。
        </p>
      ) : null}
      {message ? <p className="mt-3 text-xs font-semibold text-accent">{message}</p> : null}
      {policy?.updatedBy ? (
        <p className="mt-2 text-xs text-ink/35">最近由 {policy.updatedBy} 更新</p>
      ) : null}
    </div>
  );
}
