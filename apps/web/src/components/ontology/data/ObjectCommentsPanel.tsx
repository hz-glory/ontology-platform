"use client";

import { useCallback, useEffect, useState } from "react";

import { formatDateTime } from "@/lib/format";

type Comment = {
  id: string;
  authorName: string;
  body: string;
  mentions: string[];
  createdAt: string;
};

type InlineEdit = {
  action: string;
  property: string;
  label: string;
  value: string;
};

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as
      | { error?: { message?: string } }
      | null;
    throw new Error(payload?.error?.message ?? `请求失败 (${response.status})`);
  }
  return (await response.json()) as T;
}

type ObjectCommentsPanelProps = {
  projectId: string;
  objectType: string;
  primaryKey: string;
  timezone?: string;
  inlineEdits: InlineEdit[];
};

export function ObjectCommentsPanel({
  projectId,
  objectType,
  primaryKey,
  timezone = "UTC",
  inlineEdits,
}: ObjectCommentsPanelProps) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}`;
  const [comments, setComments] = useState<Comment[]>([]);
  const [body, setBody] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const payload = await apiFetch<{ items: Comment[] }>(`${base}/comments`);
      setComments(payload.items);
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "无法加载评论");
    }
  }, [base]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function submitComment() {
    if (!body.trim()) return;
    setBusy(true);
    setFailure(null);
    try {
      await apiFetch(`${base}/comments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ body: body.trim() }),
      });
      setBody("");
      await reload();
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "评论提交失败");
    } finally {
      setBusy(false);
    }
  }

  async function saveInline(edit: InlineEdit) {
    setBusy(true);
    setFailure(null);
    setNotice(null);
    try {
      await apiFetch(`${base}/inline-edit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: edit.action,
          property: edit.property,
          value: drafts[edit.property] ?? edit.value,
          idempotency_key: `web:${objectType}:${primaryKey}:${edit.property}:${Date.now()}`,
        }),
      });
      setNotice(`${edit.label} 已通过动作契约更新`);
      window.location.reload();
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "行内编辑失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {inlineEdits.length > 0 ? (
        <div className="rounded-xl border border-ink/10 bg-paper/60 p-3">
          <p className="text-xs font-semibold text-ink/70">行内编辑（走动作契约）</p>
          <div className="mt-3 space-y-2">
            {inlineEdits.map((edit) => (
              <div key={edit.property} className="flex items-center gap-2">
                <label className="w-28 shrink-0 text-xs text-ink/55">{edit.label}</label>
                <input
                  className="min-w-0 flex-1 rounded-lg border border-ink/15 bg-white px-2 py-1 text-sm"
                  value={drafts[edit.property] ?? edit.value}
                  onChange={(event) =>
                    setDrafts((current) => ({ ...current, [edit.property]: event.target.value }))
                  }
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void saveInline(edit)}
                  className="rounded-lg bg-ink px-3 py-1 text-xs text-white disabled:opacity-40"
                >
                  保存
                </button>
              </div>
            ))}
          </div>
          <p className="mt-2 text-[11px] leading-5 text-ink/40">
            提交后由已发布动作执行，沿用参数校验、权限、审批、幂等与审计；没有裸 PATCH 写入口。
          </p>
        </div>
      ) : null}

      {notice ? <p className="text-xs text-emerald-700">{notice}</p> : null}
      {failure ? <p className="text-xs text-red-700">{failure}</p> : null}

      <div className="space-y-3">
        {comments.length === 0 ? (
          <p className="text-sm text-ink/45">暂无评论。用 @显示名 提及同租户成员。</p>
        ) : (
          comments.map((comment) => (
            <div key={comment.id} className="rounded-xl border border-ink/10 px-3 py-2">
              <div className="flex items-center justify-between gap-3 text-xs text-ink/50">
                <span className="font-semibold text-ink/75">{comment.authorName}</span>
                <span>{formatDateTime(comment.createdAt, timezone)}</span>
              </div>
              <p className="mt-1 whitespace-pre-wrap text-sm text-ink/80">{comment.body}</p>
              {comment.mentions.length > 0 ? (
                <p className="mt-1 text-[11px] text-ink/40">提及 {comment.mentions.length} 人</p>
              ) : null}
            </div>
          ))
        )}
      </div>

      <div className="rounded-xl border border-ink/10 p-3">
        <textarea
          className="w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm"
          rows={3}
          placeholder="留下说明，用 @显示名 提及同事…"
          value={body}
          onChange={(event) => setBody(event.target.value)}
        />
        <div className="mt-2 flex items-center justify-between">
          <span className="text-[11px] text-ink/40">异步评论，不实时协同；写入对象审计。</span>
          <button
            type="button"
            disabled={busy || !body.trim()}
            onClick={() => void submitComment()}
            className="rounded-lg bg-ink px-3 py-1 text-xs text-white disabled:opacity-40"
          >
            发表评论
          </button>
        </div>
      </div>
    </div>
  );
}
