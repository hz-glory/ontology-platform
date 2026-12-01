"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";

type Attachment = {
  id: string;
  filename: string;
  contentType: string;
  size: number;
  sha256: string;
  uploadedBy: string;
  createdAt: string;
};

type ObjectAttachmentsPanelProps = {
  projectId: string;
  objectType: string;
  primaryKey: string;
  timezone?: string;
};

const UPLOAD_ROLES = new Set(["owner", "admin", "builder", "operator"]);
const ACCEPTED_TYPES = "image/png,image/jpeg,image/webp,application/pdf,text/plain,application/json,text/csv";

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function isImage(contentType: string): boolean {
  return contentType.startsWith("image/");
}

function isPdf(contentType: string): boolean {
  return contentType === "application/pdf";
}

export function ObjectAttachmentsPanel({
  projectId,
  objectType,
  primaryKey,
  timezone = "UTC",
}: ObjectAttachmentsPanelProps) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}`;
  const listUrl = `${base}/objects/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}/attachments`;
  const fileUrl = useCallback(
    (attachment: Attachment, inline = false) =>
      `${base}/attachments/${encodeURIComponent(attachment.id)}${inline ? "?inline=1" : ""}`,
    [base],
  );

  const [items, setItems] = useState<Attachment[]>([]);
  const [loading, setLoading] = useState(true);
  const [canUpload, setCanUpload] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [preview, setPreview] = useState<Attachment | null>(null);
  const [busyIndexing, setBusyIndexing] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  async function indexDocument(attachment: Attachment) {
    setBusyIndexing(attachment.id);
    setFailure(null);
    setNotice(null);
    try {
      const response = await fetch(
        `/api/backend/v1/projects/${encodeURIComponent(projectId)}/attachments/${encodeURIComponent(attachment.id)}/index`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
      );
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `索引失败（HTTP ${response.status}）`);
      }
      const result = (await response.json()) as { chunks: number };
      setNotice(`已为「${attachment.filename}」建立 ${result.chunks} 个检索分块。`);
    } catch (cause) {
      setFailure(cause instanceof Error ? cause.message : "索引失败");
    } finally {
      setBusyIndexing(null);
    }
  }

  const load = useCallback(async () => {
    setLoading(true);
    setFailure(null);
    try {
      const response = await fetch(listUrl, { cache: "no-store" });
      if (!response.ok) {
        throw new Error(`附件列表读取失败（HTTP ${response.status}）`);
      }
      const payload = (await response.json()) as { items: Attachment[] };
      setItems(payload.items ?? []);
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "附件列表读取失败");
    } finally {
      setLoading(false);
    }
  }, [listUrl]);

  useEffect(() => {
    void load();
  }, [load]);

  // In production the role comes from the session; in dev mode /me is not
  // available, so we keep the controls visible and let the API enforce roles.
  useEffect(() => {
    let cancelled = false;
    fetch("/api/auth/me", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((me: { roles?: string[] } | null) => {
        if (cancelled || !me?.roles) return;
        setCanUpload(me.roles.some((role) => UPLOAD_ROLES.has(role)));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  async function uploadFile(file: File) {
    setUploading(true);
    setFailure(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const response = await fetch(listUrl, { method: "POST", body: form });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { code?: string; message?: string };
        } | null;
        throw new Error(
          `上传失败：${payload?.error?.message ?? `HTTP ${response.status}`}`,
        );
      }
      await load();
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "附件上传失败");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function removeAttachment(attachment: Attachment) {
    if (
      !window.confirm(
        `确认删除附件「${attachment.filename}」？此操作会同时移除服务端文件，且不可恢复。`,
      )
    ) {
      return;
    }
    setFailure(null);
    try {
      const response = await fetch(fileUrl(attachment), { method: "DELETE" });
      if (!response.ok && response.status !== 204) {
        throw new Error(`删除失败（HTTP ${response.status}）`);
      }
      setPreview((current) => (current?.id === attachment.id ? null : current));
      await load();
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "附件删除失败");
    }
  }

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold">附件与证据</h3>
          <p className="mt-1 text-xs text-ink/45">
            质检照片、图纸、证书等文件；上传记录写入对象审计。
          </p>
        </div>
        <Badge tone={items.length > 0 ? "accent" : "neutral"}>{items.length}</Badge>
      </div>

      {canUpload ? (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-xl border border-dashed border-ink/15 bg-paper/40 px-3 py-3">
          <input
            ref={fileInput}
            type="file"
            accept={ACCEPTED_TYPES}
            disabled={uploading}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void uploadFile(file);
            }}
            className="block w-full text-xs text-ink/60 file:mr-3 file:rounded-lg file:border-0 file:bg-ink file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-white disabled:opacity-50"
          />
          <span className="text-[11px] text-ink/40">单文件上限 20 MB</span>
        </div>
      ) : (
        <p className="mt-4 rounded-xl border border-ink/10 bg-paper/40 px-3 py-2 text-xs text-ink/45">
          当前角色仅可查看与下载附件；上传/删除需要 operator 及以上权限。
        </p>
      )}

      {failure ? (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-rose-600">
          <Badge tone="danger">ERROR</Badge>
          {failure}
        </p>
      ) : null}
      {notice ? (
        <p className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          {notice}
        </p>
      ) : null}

      {loading ? (
        <p className="mt-4 text-xs text-ink/45">正在加载附件…</p>
      ) : items.length === 0 ? (
        <p className="mt-4 text-xs text-ink/45">暂无附件。</p>
      ) : (
        <ul className="mt-4 divide-y divide-ink/5">
          {items.map((attachment) => (
            <li key={attachment.id} className="flex items-center gap-3 py-2 first:pt-0 last:pb-0">
              {isImage(attachment.contentType) ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={fileUrl(attachment, true)}
                  alt=""
                  className="h-10 w-10 shrink-0 rounded-lg border border-ink/10 object-cover"
                />
              ) : (
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-ink/10 bg-paper text-sm">
                  {isPdf(attachment.contentType) ? "PDF" : "DOC"}
                </span>
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-semibold text-ink/80">
                  {attachment.filename}
                </p>
                <p className="mt-0.5 text-[10px] text-ink/40">
                  {formatBytes(attachment.size)} · {formatDateTime(attachment.createdAt, timezone)} ·{" "}
                  {attachment.uploadedBy}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {isImage(attachment.contentType) || isPdf(attachment.contentType) ? (
                  <button
                    type="button"
                    onClick={() => setPreview(attachment)}
                    className="rounded-lg border border-ink/10 bg-white px-2 py-1 text-[11px] font-semibold text-ink/70 hover:bg-ink/5"
                  >
                    预览
                  </button>
                ) : null}
                <a
                  href={fileUrl(attachment)}
                  className="rounded-lg border border-ink/10 bg-white px-2 py-1 text-[11px] font-semibold text-ink/70 hover:bg-ink/5"
                >
                  下载
                </a>
                {["text/plain", "text/csv", "application/json"].includes(
                  attachment.contentType,
                ) ? (
                  <button
                    type="button"
                    disabled={busyIndexing === attachment.id}
                    onClick={() => void indexDocument(attachment)}
                    className="rounded-lg border border-accent/20 bg-accent/5 px-2 py-1 text-[11px] font-semibold text-accent disabled:opacity-40"
                  >
                    {busyIndexing === attachment.id ? "索引中…" : "建索引"}
                  </button>
                ) : null}
                {canUpload ? (
                  <button
                    type="button"
                    onClick={() => void removeAttachment(attachment)}
                    className="rounded-lg border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100"
                  >
                    删除
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}

      {preview ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-6"
          role="dialog"
          aria-modal="true"
          onClick={() => setPreview(null)}
        >
          <div
            className="flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 border-b border-ink/10 px-4 py-3">
              <p className="truncate text-sm font-semibold">{preview.filename}</p>
              <button
                type="button"
                onClick={() => setPreview(null)}
                className="rounded-lg px-2 py-1 text-xs text-ink/50 hover:bg-ink/5"
              >
                关闭
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto bg-paper/60 p-4">
              {isImage(preview.contentType) ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={fileUrl(preview, true)}
                  alt={preview.filename}
                  className="mx-auto max-h-[65vh] max-w-full rounded-lg"
                />
              ) : (
                <iframe
                  src={fileUrl(preview, true)}
                  title={preview.filename}
                  className="h-[65vh] w-full rounded-lg border border-ink/10"
                />
              )}
            </div>
            <div className="flex flex-wrap items-center gap-3 border-t border-ink/10 px-4 py-3">
              <span className="font-mono text-[10px] text-ink/40">
                sha256 {preview.sha256.slice(0, 12)}…
              </span>
              {canUpload ? (
                <button
                  type="button"
                  onClick={() => void removeAttachment(preview)}
                  className="ml-auto rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                >
                  删除附件
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
