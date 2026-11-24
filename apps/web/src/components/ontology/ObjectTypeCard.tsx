import Link from "next/link";

import type { ObjectTypeIndex } from "@/lib/api";
import { formatDataType } from "@/lib/format";

import { Badge, InlineCode, StatusBadge } from "@/components/ontology/ui";

export function ObjectTypeCard({
  objectType,
  detailHref,
}: {
  objectType: ObjectTypeIndex;
  detailHref?: string;
}) {
  const config = objectType.config;
  const properties = config.properties ?? [];
  const title = config.displayName ?? objectType.apiName;

  return (
    <article className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
      <details className="group">
        <summary className="cursor-pointer list-none px-5 py-4 transition hover:bg-ink/[0.02]">
          <span className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            <span className="min-w-0">
              <span className="flex flex-wrap items-center gap-2">
                {detailHref ? (
                  <Link
                    href={detailHref}
                    onClick={(event) => event.stopPropagation()}
                    className="text-lg font-semibold hover:text-accent"
                  >
                    {title}
                  </Link>
                ) : (
                  <span className="text-lg font-semibold">{title}</span>
                )}
                <InlineCode>{objectType.apiName}</InlineCode>
                <StatusBadge status={config.status} />
              </span>
              <span className="mt-2 block text-sm leading-6 text-ink/60">
                {config.description ?? "暂无描述"}
              </span>
              <span className="mt-3 flex flex-wrap gap-2">
                <Badge>{properties.length} 个属性</Badge>
                <Badge>
                  主键 <InlineCode>{objectType.primaryKey}</InlineCode>
                </Badge>
                <Badge>
                  标题键 <InlineCode>{objectType.titleKey}</InlineCode>
                </Badge>
              </span>
            </span>
            <span
              aria-hidden
              className="hidden text-xl text-ink/30 transition-transform group-open:rotate-180 md:block"
            >
              ⌄
            </span>
          </span>
        </summary>

        <div className="border-t border-ink/10 bg-ink/[0.015] px-5 py-5">
          {properties.length === 0 ? (
            <p className="text-sm text-ink/50">这个对象类型还没有属性。</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left text-sm">
                <thead>
                  <tr className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                    <th className="pb-3 pr-4 font-medium">属性</th>
                    <th className="pb-3 pr-4 font-medium">类型</th>
                    <th className="pb-3 pr-4 font-medium">约束</th>
                    <th className="pb-3 font-medium">说明</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/5">
                  {properties.map((property) => (
                    <tr key={property.apiName} className="align-top">
                      <td className="py-3 pr-4">
                        <div className="font-medium">
                          {property.displayName ?? property.apiName}
                        </div>
                        <InlineCode>{property.apiName}</InlineCode>
                      </td>
                      <td className="py-3 pr-4 text-ink/65">
                        {formatDataType(property.dataType)}
                      </td>
                      <td className="py-3 pr-4">
                        <div className="flex flex-wrap gap-1.5">
                          {property.required ? <Badge tone="accent">必填</Badge> : null}
                          {property.unique ? <Badge>唯一</Badge> : null}
                          {property.sensitive ? <Badge tone="warning">敏感</Badge> : null}
                          {property.classification ? (
                            <Badge>{property.classification}</Badge>
                          ) : null}
                          {!property.required &&
                          !property.unique &&
                          !property.sensitive &&
                          !property.classification ? (
                            <span className="text-ink/35">—</span>
                          ) : null}
                        </div>
                      </td>
                      <td className="py-3 text-ink/55">{property.description ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </details>
    </article>
  );
}
