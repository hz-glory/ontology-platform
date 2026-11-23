// 审批治理展示工具：ISO-8601 duration 解析、到期时间计算、投票明细格式化。
//
// timeout 是本体声明里的 ISO-8601 duration（如 PT30S / PT24H），审批快照
// 原样保存。展示层用它换算「预计到期时间」，并在过期时提示：当前版本
// 的超时不会自动失效（自动取消的执行逻辑尚未启用），需要 owner 手动取消。

import type { ReactNode } from "react";

import { formatDateTime } from "@/lib/format";

export type ApprovalVote = {
  voterSubject: string;
  decision: string;
  comment: string | null;
  createdAt: string;
  stageIndex?: number;
  stageName?: string | null;
  delegatedFrom?: string | null;
};

export type ApprovalStage = {
  index: number;
  name: string;
  status: string;
  requiredRoles: string[];
  requiredGroups: string[];
  requiredUsers: string[];
  quorum: number;
  approvalCount: number;
  timeout: string | null;
};

export type ApprovalTimeoutInfo = {
  duration: string;
  expiresAt: Date | null;
  expired: boolean;
};

export type ApprovalSlaInfo = {
  remainingMs: number;
  ratio: number;
  expired: boolean;
  remainingText: string;
};

/** 解析 ISO-8601 duration（P nD T nH nM nS，支持小数秒）；不合法返回 null。 */
export function parseIsoDuration(value: string): number | null {
  const match = /^P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$/.exec(
    value,
  );
  if (!match) {
    return null;
  }
  const [, days, hours, minutes, seconds] = match;
  if (
    days === undefined &&
    hours === undefined &&
    minutes === undefined &&
    seconds === undefined
  ) {
    return null;
  }
  const totalMs =
    Number(days ?? 0) * 86_400_000 +
    Number(hours ?? 0) * 3_600_000 +
    Number(minutes ?? 0) * 60_000 +
    Number(seconds ?? 0) * 1000;
  return Number.isFinite(totalMs) ? totalMs : null;
}

/** 由 timeout 声明与审批创建时间计算到期信息；无 timeout 或解析失败返回 null。 */
export function approvalTimeoutInfo(
  timeout: string | null | undefined,
  createdAt: string | Date,
): ApprovalTimeoutInfo | null {
  if (!timeout) {
    return null;
  }
  const ms = parseIsoDuration(timeout);
  if (ms === null) {
    return null;
  }
  const start = createdAt instanceof Date ? createdAt : new Date(createdAt);
  if (Number.isNaN(start.getTime())) {
    return null;
  }
  const expiresAt = new Date(start.getTime() + ms);
  return {
    duration: timeout,
    expiresAt,
    expired: expiresAt.getTime() <= Date.now(),
  };
}

/** SLA progress for the current approval stage (0–1, clamped). */
export function approvalSlaInfo(
  timeout: string | null | undefined,
  startedAt: string | null | undefined,
  now: number = Date.now(),
): ApprovalSlaInfo | null {
  const info = approvalTimeoutInfo(timeout, startedAt ?? new Date(now).toISOString());
  if (!info?.expiresAt) {
    return null;
  }
  const remainingMs = info.expiresAt.getTime() - now;
  const totalMs = info.expiresAt.getTime() - new Date(
    startedAt ?? new Date(now).toISOString(),
  ).getTime();
  return {
    remainingMs,
    ratio: totalMs > 0 ? Math.min(1, Math.max(0, 1 - remainingMs / totalMs)) : 1,
    expired: remainingMs <= 0,
    remainingText: formatRemaining(remainingMs),
  };
}

export function formatRemaining(ms: number): string {
  if (ms <= 0) {
    return "已超时";
  }
  const minutes = Math.max(1, Math.floor(ms / 60_000));
  if (minutes < 60) {
    return `剩余 ${minutes} 分钟`;
  }
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `剩余 ${hours} 小时` : `剩余 ${hours} 小时 ${rest} 分钟`;
}

/** 超时行的展示文案；info 为 null 时不渲染。 */
export function timeoutText(info: ApprovalTimeoutInfo, timeZone: string = "UTC"): string {
  if (!info.expiresAt) {
    return `超时窗口 ${info.duration}`;
  }
  return `超时窗口 ${info.duration} · 预计到期 ${formatDateTime(info.expiresAt.toISOString(), timeZone)}`;
}

/** 投票明细摘要（审批箱卡片用）：「已投 alice✓ bob✗」样式。 */
export function voteSummary(votes: ApprovalVote[]): string | null {
  if (votes.length === 0) {
    return null;
  }
  const marks = votes
    .map((vote) => `${vote.voterSubject}${vote.decision === "approve" ? "✓" : "✗"}`)
    .join("、");
  return `已投 ${marks}`;
}

export function VoteList({
  votes,
  timeZone = "UTC",
}: {
  votes: ApprovalVote[];
  timeZone?: string;
}): ReactNode {
  if (votes.length === 0) {
    return (
      <p className="text-xs leading-5 text-ink/45">还没有投票记录。</p>
    );
  }
  return (
    <ul className="space-y-2">
      {votes.map((vote, index) => (
        <li
          key={`${vote.stageIndex ?? 0}-${vote.voterSubject}-${index}`}
          className="rounded-lg border border-ink/10 bg-ink/[0.02] px-3 py-2"
        >
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full bg-ink/5 px-2 py-0.5 text-[11px] text-ink/55">
              {vote.stageName ?? `第 ${(vote.stageIndex ?? 0) + 1} 级`}
            </span>
            <span className="font-mono text-[11px] text-ink/70">
              {vote.voterSubject}
            </span>
            {vote.delegatedFrom ? (
              <span
                title={`代表 ${vote.delegatedFrom} 决策`}
                className="rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-[11px] text-violet-700"
              >
                代理 {vote.delegatedFrom}
              </span>
            ) : null}
            <span
              className={
                vote.decision === "approve"
                  ? "rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700"
                  : "rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-700"
              }
            >
              {vote.decision === "approve" ? "通过" : "拒绝"}
            </span>
            <span className="text-[11px] text-ink/40">
              {formatDateTime(vote.createdAt, timeZone)}
            </span>
          </div>
          {vote.comment ? (
            <p className="mt-1 text-xs leading-5 text-ink/60">
              意见：{vote.comment}
            </p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

/** Reminder/escalation status badges for the current approval stage. */
export function ApprovalSlaBadges({
  remindedAt,
  escalatedAt,
  sla,
  timeZone = "UTC",
  remindedLabel,
  escalatedLabel,
}: {
  remindedAt: string | null;
  escalatedAt: string | null;
  sla: ApprovalSlaInfo | null;
  timeZone?: string;
  remindedLabel?: string;
  escalatedLabel?: string;
}): ReactNode {
  if (!remindedAt && !escalatedAt && !sla) {
    return null;
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {sla ? (
        <span
          className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
            sla.expired
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-ink/10 bg-white text-ink/55"
          }`}
        >
          {sla.remainingText}
        </span>
      ) : null}
      {remindedAt ? (
        <span
          title={`提醒时间 ${formatDateTime(remindedAt, timeZone)}`}
          className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800"
        >
          {remindedLabel ?? "已提醒"}
        </span>
      ) : null}
      {escalatedAt ? (
        <span
          title={`升级时间 ${formatDateTime(escalatedAt, timeZone)}`}
          className="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700"
        >
          {escalatedLabel ?? "已升级"}
        </span>
      ) : null}
    </div>
  );
}

const STAGE_TONE: Record<string, string> = {
  approved: "border-emerald-200 bg-emerald-50 text-emerald-700",
  pending: "border-amber-200 bg-amber-50 text-amber-800",
  rejected: "border-rose-200 bg-rose-50 text-rose-700",
  cancelled: "border-ink/10 bg-ink/5 text-ink/50",
  waiting: "border-ink/10 bg-white text-ink/40",
};

const STAGE_LABEL: Record<string, string> = {
  approved: "已通过",
  pending: "当前",
  rejected: "已拒绝",
  cancelled: "已取消",
  waiting: "等待",
};

/** Serial stage pills: completed, current and waiting levels. */
export function ApprovalStageList({
  stages,
  currentStage,
}: {
  stages: ApprovalStage[];
  currentStage: number;
}): ReactNode {
  if (stages.length <= 1) {
    return null;
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {stages.map((stage) => (
        <span
          key={stage.index}
          title={`需要 ${stage.quorum} 人审批${
            stage.timeout ? ` · 超时 ${stage.timeout}` : ""
          }`}
          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
            STAGE_TONE[stage.status] ?? STAGE_TONE.waiting
          }`}
        >
          <span className="font-mono text-[10px] opacity-70">{stage.index + 1}</span>
          {stage.name}
          <span className="opacity-70">
            {stage.status === "pending"
              ? `${stage.approvalCount}/${stage.quorum}`
              : (STAGE_LABEL[stage.status] ?? stage.status)}
          </span>
          {stage.index === currentStage && stage.status === "pending" ? (
            <span className="h-1 w-1 rounded-full bg-current" />
          ) : null}
        </span>
      ))}
    </div>
  );
}