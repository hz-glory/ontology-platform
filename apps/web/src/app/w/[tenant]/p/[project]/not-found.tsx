import Link from "next/link";

export default function ProjectNotFound() {
  return (
    <div className="min-h-screen bg-paper px-6 py-16">
      <div className="mx-auto max-w-2xl rounded-3xl border border-ink/10 bg-white p-8 text-center shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-ink/40">
          Not found
        </p>
        <h2 className="mt-3 text-2xl font-semibold tracking-tight">对象不存在或已删除</h2>
        <p className="mx-auto mt-3 max-w-xl text-sm leading-6 text-ink/60">
          该对象或记录不在当前本体中：可能是主键不存在、对象类型已下线，或记录在最近一次演示数据重置后变化。演示数据可随时由
          管理员一键重置，重置后业务主键保持不变。
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <Link
            href="/"
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
          >
            返回首页
          </Link>
        </div>
      </div>
    </div>
  );
}
