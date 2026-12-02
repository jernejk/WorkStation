import type { ReactNode } from "react";

export default function ChartCard({
  title,
  subtitle,
  children,
  className = "",
}: {
  title: string;
  subtitle?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const id = `chart-${title.replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <section className={`card flex min-w-0 flex-col p-4 ${className}`} aria-labelledby={id}>
      <h2 id={id} className="text-base font-semibold text-slate-900 dark:text-slate-100">
        {title}
      </h2>
      {subtitle && <p className="mt-0.5 text-xs muted">{subtitle}</p>}
      <div className="mt-3 min-h-0 flex-1">{children}</div>
    </section>
  );
}
