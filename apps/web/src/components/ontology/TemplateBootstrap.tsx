"use client";

// 一键「安装模板并发布」：解决新项目没有任何已发布本体时，
// 空状态只会引导用户去跑 CLI（make seed）的死胡同——生产用户的
// 浏览器里没有 make，模板安装与发布在 UI 里直接完成。

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

type TemplateCounts = {
  objectTypes: number;
  linkTypes: number;
  actionTypes: number;
};

type TemplateSummary = {
  name: string;
  version: string;
  industry: string | null;
  description: string | null;
  counts: TemplateCounts;
};

type DraftPayload = { revision: number };

const TEMPLATE_LABELS: Record<string, string> = {
  "discrete-manufacturing": "离散制造（ERP/MES/质量/HRM，31 对象）",
  "retail-supply-chain": "零售供应链（订单/库存/供应商，6 对象）",
};

function templateLabel(template: TemplateSummary): string {
  const custom = TEMPLATE_LABELS[template.name];
  const base = custom ?? template.description ?? template.name;
  if (template.counts.objectTypes > 0) {
    return `${base}（${template.counts.objectTypes} 对象 / ${template.counts.actionTypes} 动作）`;
  }
  return base;
}

async function backendJson(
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
    cache: "no-store",
  });
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  return { ok: response.ok, status: response.status, payload };
}

export function TemplateBootstrap({ projectId }: { projectId: string }) {
  const router = useRouter();
  const [templates, setTemplates] = useState<TemplateSummary[]>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [installed, setInstalled] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const { ok, payload } = await backendJson("v1/templates");
      if (cancelled || !ok) {
        return;
      }
      const list =
        (payload as { templates?: TemplateSummary[] })?.templates ?? [];
      setTemplates(list);
      setSelected(list[0]?.name ?? "");
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function installAndPublish() {
    if (!selected) {
      return;
    }
    setBusy(true);
    setError(null);
    // 1. current draft revision (may not exist yet on a blank project)
    const draft = await backendJson(`v1/projects/${projectId}/ontology/draft`);
    const draftRevision = draft.ok
      ? (draft.payload as DraftPayload)?.revision
      : null;
    // 2. install the template into the draft (skip conflicts, keep user edits)
    const install = await backendJson(
      `v1/projects/${projectId}/ontology/install-template`,
      {
        method: "POST",
        body: { template: selected, onConflict: "skip" },
        ifMatch: draftRevision !== null ? String(draftRevision) : undefined,
      },
    );
    if (!install.ok) {
      setBusy(false);
      const code = (install.payload as { error?: { code?: string } })?.error?.code;
      setError(`安装模板失败（${code ?? install.status}）`);
      return;
    }
    // 3. publish the resulting draft
    const newRevision = (install.payload as { draft?: DraftPayload })?.draft?.revision;
    const publish = await backendJson(
      `v1/projects/${projectId}/ontology/draft/publish`,
      { method: "POST", ifMatch: String(newRevision ?? "") },
    );
    setBusy(false);
    if (!publish.ok) {
      const code = (publish.payload as { error?: { code?: string } })?.error?.code;
      setError(`发布失败（${code ?? publish.status}）`);
      return;
    }
    setInstalled(TEMPLATE_LABELS[selected] ?? selected);
    router.refresh();
  }

  if (installed) {
    return (
      <p className="text-xs leading-5 text-emerald-700">
        ✓ 已安装并发布「{installed}」模板，数据与动作已就绪。
      </p>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        aria-label="选择起始模板"
        className="rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm text-ink outline-none transition focus:border-accent"
        value={selected}
        onChange={(event) => setSelected(event.target.value)}
      >
        {templates.map((template) => (
          <option key={template.name} value={template.name}>
            {templateLabel(template)}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:cursor-not-allowed disabled:opacity-50"
        disabled={busy || !selected}
        onClick={installAndPublish}
      >
        {busy ? "安装中…" : "安装模板并发布"}
      </button>
      {error ? <span className="text-xs text-red-700">{error}</span> : null}
      <span className="text-xs text-ink/40">开发者也可运行 make seed</span>
    </div>
  );
}
