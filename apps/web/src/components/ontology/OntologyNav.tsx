"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const tabs = [
  { label: "概览", segment: "" },
  { label: "搜索", segment: "search" },
  { label: "图谱", segment: "map" },
  { label: "数据", segment: "data" },
  { label: "视图", segment: "views" },
  { label: "探索", segment: "explorer" },
  { label: "自动化", segment: "automations" },
  { label: "导入", segment: "imports" },
  { label: "指标", segment: "kpis" },
  { label: "隔离区", segment: "quarantine" },
  { label: "集成", segment: "integrations" },
  { label: "对象类型", segment: "objects" },
  { label: "接口", segment: "interfaces" },
  { label: "关系", segment: "links" },
  { label: "动作", segment: "actions" },
  { label: "执行日志", segment: "actions/executions" },
  { label: "行动分析", segment: "action-log-explorer" },
  { label: "AI 建模", segment: "assist" },
  { label: "设计", segment: "designer" },
  { label: "编辑", segment: "editor" },
  { label: "版本", segment: "versions" },
  { label: "分支", segment: "branches" },
  { label: "待发布提案", segment: "proposals" },
  { label: "模型与用量", segment: "model-ops" },
  { label: "评测", segment: "eval" },
  { label: "会话", segment: "sessions" },
  { label: "文档检索", segment: "documents" },
];

export function OntologyNav({ basePath }: { basePath: string }) {
  const pathname = usePathname();
  const matches = tabs.filter((tab) => {
    const href = tab.segment ? `${basePath}/${tab.segment}` : basePath;
    if (tab.segment === "") {
      return pathname === basePath || pathname === `${basePath}/`;
    }
    return pathname === href || pathname.startsWith(`${href}/`);
  });
  const activeHref = matches
    .map((tab) => (tab.segment ? `${basePath}/${tab.segment}` : basePath))
    .sort((left, right) => right.length - left.length)[0];

  return (
    <nav aria-label="本体导航" className="mt-6 flex gap-1 overflow-x-auto">
      {tabs.map((tab) => {
        const href = tab.segment ? `${basePath}/${tab.segment}` : basePath;
        const active = href === activeHref;
        return (
          <Link
            key={tab.segment || "overview"}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`shrink-0 rounded-full px-4 py-2 text-sm font-medium transition ${
              active
                ? "bg-ink text-white shadow-sm"
                : "text-ink/60 hover:bg-ink/5 hover:text-ink"
            }`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
