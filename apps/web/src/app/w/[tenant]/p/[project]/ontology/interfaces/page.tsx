import Link from "next/link";

import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchInterfaces } from "@/lib/api";
import type { InterfaceView } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type InterfacesPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function InterfacesPage({ params }: InterfacesPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const interfaces = await fetchInterfaces(context.project.id).catch(() => []);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema"
        title="接口与实现"
        description="接口定义对象类型必须满足的属性契约；发布时校验实现完整性，运行时可查看每个接口的实现者。"
        actions={<Badge>{interfaces.length} 个接口</Badge>}
      />

      {interfaces.length === 0 ? (
        <EmptyState
          title="暂无接口定义"
          description="在 Ontology 设计器的「接口」页签定义接口，并让对象类型实现它。"
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {interfaces.map((item) => (
            <InterfaceCard key={item.apiName} item={item} basePath={basePath} />
          ))}
        </div>
      )}
    </div>
  );
}

function InterfaceCard({ item, basePath }: { item: InterfaceView; basePath: string }) {
  return (
    <Panel>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{item.displayName}</h3>
        <Badge tone="accent">{item.implementers.length} 个实现</Badge>
        <span className="font-mono text-[10px] text-ink/35">{item.apiName}</span>
      </div>
      {item.description ? (
        <p className="mt-2 text-xs leading-5 text-ink/50">{item.description}</p>
      ) : null}
      <div className="mt-4">
        <p className="text-xs font-semibold text-ink/60">属性契约</p>
        <ul className="mt-2 space-y-1">
          {item.properties.map((prop) => (
            <li key={prop.apiName} className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-medium">{prop.displayName ?? prop.apiName}</span>
              <span className="font-mono text-[10px] text-ink/35">{prop.dataType?.type}</span>
              {prop.required ? <Badge tone="warning">必填</Badge> : null}
            </li>
          ))}
        </ul>
      </div>
      <div className="mt-4 border-t border-ink/10 pt-3">
        <p className="text-xs font-semibold text-ink/60">实现对象类型</p>
        {item.implementers.length === 0 ? (
          <p className="mt-2 text-xs text-ink/40">暂无实现者。</p>
        ) : (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {item.implementers.map((name) => (
              <Link
                key={name}
                href={`${basePath}/objects/${encodeURIComponent(name)}`}
                className="rounded-full border border-ink/10 bg-paper px-2.5 py-1 text-[11px] font-medium text-ink/70 hover:bg-ink/5"
              >
                {name}
              </Link>
            ))}
          </div>
        )}
      </div>
    </Panel>
  );
}
