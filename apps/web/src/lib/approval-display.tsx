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
};

export type ApprovalTimeoutInfo = {
  duration: string;
  expiresAt: Date | null;
  expired: boolean;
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
          key={`${vote.voterSubject}-${index}`}
          className="rounded-lg border border-ink/10 bg-ink/[0.02] px-3 py-2"
        >
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-mono text-[11px] text-ink/70">
              {vote.voterSubject}
            </span>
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