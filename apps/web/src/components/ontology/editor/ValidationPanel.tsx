import type { ValidationIssue, ValidationResult } from "@/lib/api";

import { Badge, InlineCode } from "@/components/ontology/ui";

export function ValidationPanel({ validation }: { validation: ValidationResult }) {
  const issues = [...validation.errors, ...validation.warnings];

  return (
    <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
        <div>
          <h3 className="text-sm font-semibold">校验结果</h3>
          <p className="mt-0.5 text-xs text-ink/45">
            {validation.errors.length} errors · {validation.warnings.length} warnings
          </p>
        </div>
        <Badge tone={validation.ok ? "success" : "danger"}>
          {validation.ok ? "可发布" : "不可发布"}
        </Badge>
      </header>

      <div className="max-h-[28rem] space-y-3 overflow-y-auto p-4">
        {validation.ok && validation.warnings.length === 0 ? (
          <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            校验通过，没有错误或警告。
          </p>
        ) : null}

        {issues.length === 0 ? (
          <p className="text-sm text-ink/50">没有需要展示的校验问题。</p>
        ) : (
          issues.map((issue, index) => (
            <IssueCard
              key={`${issue.code}-${issue.path ?? ""}-${index}`}
              issue={issue}
              severity={validation.errors.includes(issue) ? "error" : "warning"}
            />
          ))
        )}
      </div>
    </section>
  );
}

function IssueCard({
  issue,
  severity,
}: {
  issue: ValidationIssue;
  severity: "error" | "warning";
}) {
  const isError = severity === "error";
  return (
    <article
      className={`rounded-xl border px-3 py-3 ${
        isError
          ? "border-rose-200 bg-rose-50/60"
          : "border-amber-200 bg-amber-50/60"
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={isError ? "danger" : "warning"}>{issue.code}</Badge>
        {issue.stage ? (
          <span className="text-xs text-ink/45">{issue.stage}</span>
        ) : null}
      </div>
      <p className="mt-2 text-sm leading-6 text-ink/75">{issue.message}</p>
      {issue.path ? (
        <p className="mt-1 text-xs text-ink/45">
          path <InlineCode>{issue.path}</InlineCode>
        </p>
      ) : null}
      {issue.suggestion ? (
        <p className="mt-1 text-xs leading-5 text-ink/50">建议：{issue.suggestion}</p>
      ) : null}
    </article>
  );
}
