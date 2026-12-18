export function Placeholder({ title, milestone }: { title: string; milestone: string }) {
  return (
    <div className="p-8">
      <h1 className="mb-2 text-2xl font-semibold">{title}</h1>
      <p className="text-sm text-neutral-400">Cette page arrive au jalon {milestone}.</p>
    </div>
  );
}
