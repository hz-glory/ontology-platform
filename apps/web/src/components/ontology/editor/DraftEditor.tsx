"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import { useEffect, useState } from "react";
import type { KeyboardEvent } from "react";

import { DiffPanel } from "@/components/ontology/editor/DiffPanel";
import { ValidationPanel } from "@/components/ontology/editor/ValidationPanel";
import { Badge } from "@/components/ontology/ui";
import type { OntologyDiff, ValidationResult } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { EditorActionResult, EditorIntent } from "@/lib/ontology-editor";
import {
  diffDraftAction,
  discardDraftAction,
  publishDraftAction,
  reloadDraftAction,
  saveDraftAction,
  validateDraftAction,
} from "@/app/w/[tenant]/p/[project]/ontology/editor/actions";

type DraftEditorProps = {
  tenant: string;
  project: string;
  initialYaml: string;
  initialRevision: number;
  initialVersion: number;
  initialUpdatedAt: string;
  initialPublishedVersion: number | null;
};

export function DraftEditor({
  tenant,
  project,
  initialYaml,
  initialRevision,
  initialVersion,
  initialUpdatedAt,
  initialPublishedVersion,
}: DraftEditorProps) {
  const timezone = useTimezone();
  const [yaml, setYaml] = useState(initialYaml);
  const [savedYaml, setSavedYaml] = useState(initialYaml);
  const [revision, setRevision] = useState(initialRevision);
  const [version, setVersion] = useState(initialVersion);
  const [updatedAt, setUpdatedAt] = useState(initialUpdatedAt);
  const [publishedVersion, setPublishedVersion] = useState<number | null>(
    initialPublishedVersion,
  );
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [diff, setDiff] = useState<OntologyDiff | null>(null);
  const [result, setResult] = useState<EditorActionResult | null>(null);
  const [pendingIntent, setPendingIntent] = useState<EditorIntent | null>(null);
  const [draftMissing, setDraftMissing] = useState(false);

  const dirty = yaml !== savedYaml;
  const pending = pendingIntent !== null;
  const lineCount = yaml.split("\n").length;

  useEffect(() => {
    if (!dirty) {
      return;
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [dirty]);

  function updateYaml(next: string) {
    setYaml(next);
    setValidation(null);
    setDiff(null);
    setResult(null);
  }

  function applyResult(next: EditorActionResult) {
    setResult(next);
    if (next.yaml !== undefined) {
      setYaml(next.yaml);
      setSavedYaml(next.yaml);
    }
    if (next.savedYaml !== undefined) {
      setSavedYaml(next.savedYaml);
    }
    if (next.revision !== undefined) {
      setRevision(next.revision);
    }
    if (next.version !== undefined) {
      setVersion(next.version);
    }
    if (next.updatedAt !== undefined) {
      setUpdatedAt(next.updatedAt);
    }
    if (next.publishedVersion !== undefined) {
      setPublishedVersion(next.publishedVersion);
    }
    if (next.intent === "reload" || next.intent === "discard") {
      setValidation(next.validation ?? null);
      setDiff(next.diff ?? null);
    } else {
      if (next.validation !== undefined) {
        setValidation(next.validation);
      }
      if (next.diff !== undefined) {
        setDiff(next.diff);
      }
    }
    if (next.emptyDraft) {
      setDraftMissing(true);
    } else if (next.yaml !== undefined) {
      setDraftMissing(false);
    }
  }

  async function runAction(intent: EditorIntent, task: () => Promise<EditorActionResult>) {
    if (pending) {
      return;
    }
    setPendingIntent(intent);
    try {
      const next = await task();
      applyResult(next);
    } catch (error) {
      setResult({
        ok: false,
        intent,
        code: "ACTION_FAILED",
        message: error instanceof Error ? error.message : "操作失败，请重试。",
      });
    } finally {
      setPendingIntent(null);
    }
  }

  function request(): { tenant: string; project: string; revision: number; yaml: string } {
    return { tenant, project, revision, yaml };
  }

  function saveDraft() {
    if (!dirty) {
      return Promise.resolve();
    }
    return runAction("save", () => saveDraftAction(request()));
  }

  function validate() {
    return runAction("validate", () => validateDraftAction(request()));
  }

  function showDiff() {
    return runAction("diff", () => diffDraftAction(request()));
  }

  function publish() {
    return runAction("publish", () => publishDraftAction(request()));
  }

  function discard() {
    const confirmed = window.confirm(
      "丢弃当前 draft，并从最新 published 版本重建草稿？未保存的编辑会丢失。",
    );
    if (!confirmed) {
      return;
    }
    void runAction("discard", () => discardDraftAction(request()));
  }

  function reload() {
    if (dirty) {
      const confirmed = window.confirm("重新加载会丢失未保存的 YAML 修改，继续？");
      if (!confirmed) {
        return;
      }
    }
    void runAction("reload", () => reloadDraftAction({ tenant, project }));
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      void saveDraft();
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      const target = event.currentTarget;
      const start = target.selectionStart;
      const end = target.selectionEnd;
      const next = `${yaml.slice(0, start)}  ${yaml.slice(end)}`;
      updateYaml(next);
      requestAnimationFrame(() => {
        target.selectionStart = start + 2;
        target.selectionEnd = start + 2;
      });
    }
  }

  if (draftMissing) {
    return (
      <div className="space-y-4">
        {result ? <NoticeCard result={result} onReload={reload} pending={pending} /> : null}
        <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
          <h2 className="text-lg font-semibold">当前没有可用 draft</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-ink/55">
            草稿已被删除，但自动重建失败或项目没有 published 版本。请先修复 API / 版本数据，
            或重新安装模板后再加载。
          </p>
          <button
            type="button"
            onClick={reload}
            disabled={pending}
            className="mt-5 rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            重新加载
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-ink/10 bg-white px-4 py-3 shadow-sm">
        <Badge tone="accent">draft v{version}</Badge>
        <Badge>revision {revision}</Badge>
        <Badge tone={publishedVersion === null ? "warning" : "success"}>
          {publishedVersion === null ? "no published" : `published v${publishedVersion}`}
        </Badge>
        <Badge tone={dirty ? "warning" : "success"}>{dirty ? "未保存" : "已同步"}</Badge>
        <span className="hidden text-xs text-ink/40 lg:inline">
          最近保存 {formatDateTime(updatedAt, timezone)}
        </span>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void saveDraft()}
            disabled={pending || !dirty}
            className="rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "save" ? "保存中…" : "保存"}
          </button>
          <button
            type="button"
            onClick={() => void validate()}
            disabled={pending}
            title="先保存当前 YAML，再运行服务端校验"
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "validate" ? "校验中…" : "校验"}
          </button>
          <button
            type="button"
            onClick={() => void showDiff()}
            disabled={pending}
            title="先保存当前 YAML，再与最新 published 比较"
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "diff" ? "Diff 中…" : "Diff"}
          </button>
          <button
            type="button"
            onClick={() => void publish()}
            disabled={pending}
            title="先保存当前 YAML，再校验并发布"
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "publish" ? "发布中…" : "发布"}
          </button>
          <button
            type="button"
            onClick={discard}
            disabled={pending}
            className="rounded-lg border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "discard" ? "丢弃中…" : "丢弃"}
          </button>
          <button
            type="button"
            onClick={reload}
            disabled={pending}
            className="rounded-lg px-2 py-2 text-xs font-semibold text-ink/45 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "reload" ? "加载中…" : "重新加载"}
          </button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(360px,0.65fr)]">
        <section className="overflow-hidden rounded-2xl border border-ink/10 bg-[#0b1220] shadow-sm">
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-2.5 text-xs text-white/45">
            <span className="font-mono">ontology.yaml</span>
            <span>
              {lineCount} lines · YAML · {dirty ? "unsaved" : "saved"}
            </span>
          </div>
          <textarea
            aria-label="Ontology YAML draft"
            value={yaml}
            onChange={(event) => updateYaml(event.target.value)}
            onKeyDown={handleKeyDown}
            spellCheck={false}
            autoCapitalize="off"
            autoCorrect="off"
            wrap="off"
            className="min-h-[68vh] w-full resize-y bg-transparent px-5 py-4 font-mono text-[13px] leading-6 text-slate-100 outline-none selection:bg-accent/40"
          />
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 px-4 py-2 text-xs text-white/35">
            <span>⌘S / Ctrl+S 保存 · Tab 插入 2 个空格</span>
            <span>{dirty ? "有未保存修改" : "已保存到 draft"}</span>
          </div>
        </section>

        <aside className="space-y-4">
          {result ? <NoticeCard result={result} onReload={reload} pending={pending} /> : null}
          {validation ? <ValidationPanel validation={validation} /> : null}
          {diff ? <DiffPanel diff={diff} /> : null}
          <WorkflowCard />
        </aside>
      </div>
    </div>
  );
}

function NoticeCard({
  result,
  onReload,
  pending,
}: {
  result: EditorActionResult;
  onReload: () => void;
  pending: boolean;
}) {
  const warning = result.ok && result.validation !== undefined && !result.validation.ok;
  const tone = result.conflict || warning ? "warning" : result.ok ? "success" : "danger";
  const styles =
    tone === "success"
      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
      : tone === "warning"
        ? "border-amber-200 bg-amber-50 text-amber-900"
        : "border-rose-200 bg-rose-50 text-rose-900";
  const badgeTone = tone === "success" ? "success" : tone === "warning" ? "warning" : "danger";

  return (
    <section
      aria-live="polite"
      className={`rounded-2xl border px-4 py-3 text-sm shadow-sm ${styles}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={badgeTone}>{result.ok ? "OK" : "ERROR"}</Badge>
        {result.code ? (
          <span className="font-mono text-[0.72rem] opacity-70">{result.code}</span>
        ) : null}
        {result.requestId ? (
          <span className="ml-auto max-w-full truncate font-mono text-[0.68rem] opacity-45">
            request {result.requestId}
          </span>
        ) : null}
      </div>
      <p className="mt-2 leading-6">{result.message}</p>
      {result.conflict ? (
        <button
          type="button"
          onClick={onReload}
          disabled={pending}
          className="mt-3 rounded-lg bg-amber-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
        >
          重新加载最新 draft
        </button>
      ) : null}
    </section>
  );
}

function WorkflowCard() {
  return (
    <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
      <h3 className="text-sm font-semibold text-ink">编辑流程</h3>
      <ol className="mt-2 list-decimal space-y-1 pl-4">
        <li>直接修改 YAML；Tab 缩进，⌘S / Ctrl+S 保存。</li>
        <li>校验和 Diff 会先保存当前 YAML，再读取服务端结果。</li>
        <li>发布成功后自动切到新 draft，并刷新 published 索引。</li>
        <li>丢弃会删除 draft，再从最新 published 重建。</li>
      </ol>
      <p className="mt-3 border-t border-ink/10 pt-3">
        所有写操作携带 If-Match revision。遇到冲突时先重新加载，再提交修改。
      </p>
    </section>
  );
}