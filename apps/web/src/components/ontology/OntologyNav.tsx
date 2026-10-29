"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const tabs = [
  { label: "概览", segment: "" },
  { label: "图谱", segment: "map" },
  { label: "数据", segment: "data" },
  { label: "对象类型", segment: "objects" },
  { label: "关系", segment: "links" },
  { label: "动作", segment: "actions" },
  { label: "设计", segment: "designer" },
  { label: "编辑", segment: "editor" },
  { label: "版本", segment: "versions" },
];

export function OntologyNav({ basePath }: { basePath: string }) {
  const pathname = usePathname();

  return (
    <nav aria-label="本体导航" className="mt-6 flex gap-1 overflow-x-auto">
      {tabs.map((tab) => {
        const href = tab.segment ? `${basePath}/${tab.segment}` : basePath;
        const active =
          pathname === href ||
          (tab.segment !== "" && pathname.startsWith(`${href}/`)) ||
          (tab.segment === "" && pathname === `${basePath}/`);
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
