export default function OntologyLoading() {
  return (
    <div className="animate-pulse space-y-6">
      <div className="h-8 w-64 rounded bg-ink/10" />
      <div className="h-4 w-full max-w-2xl rounded bg-ink/5" />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((item) => (
          <div key={item} className="h-28 rounded-2xl border border-ink/10 bg-white" />
        ))}
      </div>
      <div className="h-64 rounded-2xl border border-ink/10 bg-white" />
    </div>
  );
}
