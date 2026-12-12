"use client";

import { useState } from "react";

import { applyOntologyAssist, suggestOntology, type AssistResult } from "@/lib/api";

const SAMPLE_DDL = `CREATE TABLE sales_order (
  order_id VARCHAR(40) PRIMARY KEY NOT NULL,
  order_number TEXT NOT NULL,
  total_amount NUMERIC(18,2),
  supplier_id VARCHAR(40)
);
CREATE TABLE supplier (
  supplier_id VARCHAR(40) PRIMARY KEY NOT NULL,
  name TEXT NOT NULL
);
ALTER TABLE sales_order ADD CONSTRAINT fk_supplier
  FOREIGN KEY (supplier_id) REFERENCES supplier(supplier_id);`;

export function OntologyAssistForm({
  projectId,
  draftRevision,
}: {
  projectId: string;
  draftRevision: number;
}) {
  const [ddl, setDdl] = useState(SAMPLE_DDL);
  const [result, setResult] = useState<AssistResult | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function suggest() {
    setBusy(true);
    setMessage("");
    try {
      setResult(await suggestOntology(projectId, ddl));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!result) return;
    setBusy(true);
    setMessage("");
    try {
      const applied = await applyOntologyAssist(projectId, result.pack, draftRevision);
      setMessage(`已写入草稿 revision ${String(applied.draftRevision ?? "")}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "写入草稿失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <textarea
        aria-label="源 schema DDL"
        value={ddl}
        onChange={(event) => setDdl(event.target.value)}
        rows={14}
        className="w-full rounded-lg border border-ink/15 bg-white p-3 font-mono text-[11px] leading-5"
      />
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy || !ddl.trim()}
          onClick={() => void suggest()}
          className="rounded-full bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
        >
          生成本体草稿
        </button>
        <button
          type="button"
          disabled={busy || !result?.applicable}
          onClick={() => void apply()}
          className="rounded-full border border-accent/30 bg-accent/5 px-4 py-2 text-xs font-semibold text-accent disabled:opacity-50"
        >
          写入草稿（不发布）
        </button>
        {message ? <span className="text-xs text-ink/60">{message}</span> : null}
      </div>
      {result ? (
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <p className="text-xs font-semibold text-ink/60">
              建议（{result.suggestions.length} 条，{result.sourceTables} 张表）
            </p>
            <ul className="mt-2 space-y-1 text-[11px] text-ink/70">
              {result.suggestions.map((item, index) => (
                <li key={`${item.apiName}-${index}`} className="rounded border border-ink/10 px-2 py-1">
                  {item.kind} · {item.apiName} · {item.reason}（{Math.round(item.confidence * 100)}%）
                </li>
              ))}
            </ul>
          </div>
          <div>
            <p className="text-xs font-semibold text-ink/60">草稿本体（可 diff / 人工覆盖）</p>
            <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-ink/5 p-3 text-[10px] leading-4">
              {JSON.stringify(result.spec, null, 2)}
            </pre>
          </div>
        </div>
      ) : null}
    </div>
  );
}
