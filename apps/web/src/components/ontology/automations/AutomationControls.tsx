"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { pauseAutomation, resumeAutomation, runAutomation } from "@/lib/api";

type Props = {
  projectId: string;
  name: string;
  paused: boolean;
};

export function AutomationControls({ projectId, name, paused }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function act(action: "run" | "pause" | "resume") {
    setBusy(true);
    setMessage("");
    try {
      if (action === "run") await runAutomation(projectId, name);
      else if (action === "pause") await pauseAutomation(projectId, name);
      else await resumeAutomation(projectId, name);
      setMessage(action === "run" ? "已执行，请查看执行历史" : action === "pause" ? "已暂停" : "已恢复");
      router.refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        disabled={busy}
        onClick={() => void act("run")}
        className="rounded-full bg-ink px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
      >
        手动执行
      </button>
      {paused ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => void act("resume")}
          className="rounded-full border border-ink/15 px-3 py-1.5 text-xs font-medium text-ink disabled:opacity-50"
        >
          恢复
        </button>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={() => void act("pause")}
          className="rounded-full border border-ink/15 px-3 py-1.5 text-xs font-medium text-ink disabled:opacity-50"
        >
          暂停
        </button>
      )}
      {message ? <span className="text-[11px] text-ink/50">{message}</span> : null}
    </div>
  );
}
