import { useEffect, useRef } from "react";

export default function SelectAll({
  all,
  some,
  onChange,
  label = "Select all",
}: {
  all: boolean;
  some: boolean;
  onChange: (on: boolean) => void;
  label?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = some;
  }, [some]);
  return (
    <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
      <input ref={ref} type="checkbox" checked={all} onChange={(e) => onChange(e.target.checked)} aria-label={label} />
      Select all
    </label>
  );
}