interface Item {
  name?: string | number;
  value?: string | number | (string | number)[];
  color?: string;
  payload?: { fill?: string };
}

// Recharts passes active/payload/label to a custom content element.
export default function ChartTooltip({
  active,
  payload,
  label,
  unit = "",
}: {
  active?: boolean;
  payload?: Item[];
  label?: string | number;
  unit?: string;
}) {
  if (!active || !payload?.length) return null;
  const shown = payload.filter((p) => Number(p.value) > 0);
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg dark:border-slate-600 dark:bg-slate-800">
      {label !== undefined && label !== "" && (
        <div className="mb-1 font-semibold text-slate-900 dark:text-slate-100">{label}</div>
      )}
      <ul className="space-y-0.5">
        {(shown.length ? shown : payload).map((p, i) => (
          <li key={i} className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
            <span
              className="h-2.5 w-2.5 rounded-sm"
              style={{ background: p.color ?? p.payload?.fill }}
              aria-hidden
            />
            <span>{p.name}</span>
            <span className="ml-auto pl-3 font-semibold tabular-nums">
              {String(p.value)}
              {unit}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
