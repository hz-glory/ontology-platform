"use client";

import { useCallback, useEffect, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";

type Hit = {
  score: number;
  chunkIndex: number;
  text: string;
  charStart: number;
  charEnd: number;
  attachmentId: string;
  filename: string | null;
  objectId: string | null;
};

type IndexedDoc = { attachmentId: string; filename: string | null };

export function DocumentSearch({
  projectId,
  initialQuery = "",
}: {
  projectId: string;
  initialQuery?: string;
}) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}`;
  const [docs, setDocs] = useState<IndexedDoc[]>([]);
  const [query, setQuery] = useState(initialQuery);
  const [hits, setHits] = useState<Hit[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`${base}/documents`, { cache: "no-store" });
      if (!response.ok) return;
      const payload = (await response.json()) as { items: IndexedDoc[] };
      setDocs(payload.items ?? []);
    } catch {
      // Non-fatal: the index may be empty.
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  const runSearch = useCallback(
    async (text: string) => {
      if (!text.trim()) return;
      setQuery(text);
      setBusy(true);
      setError(null);
      try {
        const response = await fetch(`${base}/documents/search`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: text.trim(), limit: 10 }),
        });
        if (!response.ok) {
          const payload = (await response.json().catch(() => null)) as {
            error?: { code?: string; message?: string };
          } | null;
          throw new Error(payload?.error?.message ?? `检索失败（HTTP ${response.status}）`);
        }
        setHits(((await response.json()) as { items: Hit[] }).items ?? []);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "检索失败");
        setHits([]);
      } finally {
        setBusy(false);
      }
    },
    [base],
  );

  useEffect(() => {
    if (initialQuery.trim()) void runSearch(initialQuery);
  }, [initialQuery, runSearch]);

  function search(event: React.FormEvent) {
    event.preventDefault();
    void runSearch(query);
  }

  return (
    <div className="space-y-6">
      <Panel>
        <h3 className="text-base font-semibold">文档检索</h3>
        <p className="mt-1 text-xs text-ink/45">
          文本类附件建立分块索引后，可按语义相似度检索片段。当前支持纯文本、CSV、JSON；PDF/图片需外部 OCR，暂不索引。
        </p>
        <form onSubmit={(event) => void search(event)} className="mt-4 flex flex-wrap gap-3">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="输入自然语言问题或关键词"
            className="min-w-64 flex-1 rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={busy || !query.trim()}
            className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            检索
          </button>
        </form>
        {error ? <p className="mt-3 text-xs text-rose-600">{error}</p> : null}
      </Panel>

      <Panel>
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-base font-semibold">检索结果</h3>
          <Badge>{hits.length}</Badge>
        </div>
        {hits.length === 0 ? (
          <p className="mt-4 text-xs text-ink/45">暂无结果。先在对象详情的附件面板中建立索引。</p>
        ) : (
          <ul className="mt-4 space-y-3">
            {hits.map((hit, index) => (
              <li key={index} className="rounded-xl border border-ink/10 bg-paper/40 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">{hit.score.toFixed(4)}</Badge>
                  <span className="text-xs font-semibold">{hit.filename ?? hit.attachmentId}</span>
                  <span className="font-mono text-[10px] text-ink/35">
                    chunk {hit.chunkIndex} · {hit.charStart}-{hit.charEnd}
                  </span>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-xs leading-6 text-ink/70">
                  {hit.text}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel>
        <h3 className="text-base font-semibold">已索引文档</h3>
        {docs.length === 0 ? (
          <p className="mt-3 text-xs text-ink/45">暂无已索引文档。</p>
        ) : (
          <ul className="mt-3 space-y-1">
            {docs.map((doc) => (
              <li key={doc.attachmentId} className="text-xs text-ink/60">
                {doc.filename ?? doc.attachmentId}
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
