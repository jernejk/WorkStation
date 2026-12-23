import { useEffect, useState } from "react";
import { api } from "../api/client";
import { dayName, daysLabel, firstDay, LOCALE, regionFirstDay, setFirstDay } from "../lib/locale";
import { useApi } from "../lib/useApi";
import { TEXT_SIZES, useTheme } from "../theme/ThemeContext";
import LoadProblem from "./LoadProblem";

export type Personal = {
  work_hours: { start: number; end: number; days: number[] };
  english: string;
  english_device: string;
  english_options: string[];
};

/** 8.5 → "8:30 am" (in the computer's own format); 24 → "midnight". */
export const hourName = (h: number) =>
  h === 24 ? "midnight" : new Date(2024, 0, 1, Math.floor(h), Math.round((h % 1) * 60)).toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit" });

const HALF_HOURS = Array.from({ length: 49 }, (_, i) => i / 2); // 0, 0.5 … 24

/** One line for a closed card: "8:00 am to 6:00 pm, Monday to Friday · weeks start Monday · Australian English". */
export function personalSummary(p: Personal | null | undefined): string | undefined {
  if (!p) return undefined;
  const h = p.work_hours;
  return `${hourName(h.start)} to ${hourName(h.end)}, ${daysLabel(h.days)} · weeks start ${dayName(firstDay())} · ${p.english}`;
}

/** A row of buttons, one pressed. */
export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; className?: string }[];
  onChange: (v: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-600">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          aria-pressed={value === o.value}
          className={`rounded-md px-4 py-1.5 text-sm font-medium ${o.className ?? ""} ${
            value === o.value
              ? "bg-brand-600 text-white dark:bg-brand-500"
              : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Light or dark, and the text size. Saved as soon as they're chosen. */
export function AppearanceFields() {
  const { theme, toggle, textSize, setTextSize } = useTheme();
  return (
    <div className="flex flex-wrap gap-x-10 gap-y-4">
      <div>
        <div className="eyebrow mb-2">Theme</div>
        <Segmented
          label="Theme"
          value={theme}
          options={[
            { value: "light", label: "☀️ Light" },
            { value: "dark", label: "🌙 Dark" },
          ]}
          onChange={(v) => v !== theme && toggle()}
        />
      </div>
      <div>
        <div className="eyebrow mb-2">Text size</div>
        <Segmented
          label="Text size"
          value={textSize}
          options={TEXT_SIZES.map((s, i) => ({ value: s.value, label: s.label, className: ["text-xs", "text-sm", "text-base"][i] }))}
          onChange={setTextSize}
        />
      </div>
    </div>
  );
}

function Pick({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="eyebrow mb-1 block" htmlFor={id}>
        {label}
      </label>
      {children}
    </div>
  );
}

/**
 * My working week (hours and days, for Work patterns), the day weeks start on (for lists and charts), and the English
 * the AI writes in. Used in Settings and in setup; `saveLabel` and `onSaved` let setup carry on after saving.
 */
export function PersonaliseFields({ saveLabel = "Save", onSaved }: { saveLabel?: string; onSaved?: () => void }) {
  const { data, error, reload } = useApi<Personal>("/api/settings/app");
  const [hours, setHours] = useState<Personal["work_hours"] | null>(null);
  const [english, setEnglish] = useState("");
  const [week, setWeek] = useState(firstDay());
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (data && !hours) {
      setHours(data.work_hours);
      setEnglish(data.english);
    }
  }, [data, hours]);
  if (!hours || !data) return error ? <LoadProblem error={error} reload={reload} /> : <p className="text-sm muted">Loading…</p>;

  const valid = hours.end > hours.start && hours.days.length > 0;
  const changed =
    JSON.stringify(hours) !== JSON.stringify({ ...data.work_hours, days: [...data.work_hours.days].sort() }) ||
    english !== data.english ||
    week !== firstDay();
  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      await api.put("/api/settings/app", { work_start_hour: hours!.start, work_end_hour: hours!.end, work_days: hours!.days, english });
      setFirstDay(week === regionFirstDay() ? null : week);
      await reload();
      setMsg({ ok: true, text: "Saved. WorkStation uses them straight away." });
      onSaved?.();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }
  const order = Array.from({ length: 7 }, (_, k) => (k + week) % 7);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="flex items-end gap-2">
          <Pick id="hours-start" label="Working from">
            <select id="hours-start" className="input" value={hours.start} onChange={(e) => setHours({ ...hours, start: Number(e.target.value) })}>
              {HALF_HOURS.filter((h) => h < 24).map((h) => (
                <option key={h} value={h}>
                  {hourName(h)}
                </option>
              ))}
            </select>
          </Pick>
          <Pick id="hours-end" label="To">
            <select id="hours-end" className="input" value={hours.end} onChange={(e) => setHours({ ...hours, end: Number(e.target.value) })}>
              {HALF_HOURS.filter((h) => h > 0).map((h) => (
                <option key={h} value={h}>
                  {hourName(h)}
                </option>
              ))}
            </select>
          </Pick>
        </div>
        <div>
          <div className="eyebrow mb-1">On</div>
          <div role="group" aria-label="Working days" className="flex flex-wrap gap-1">
            {order.map((d) => {
              const on = hours.days.includes(d);
              return (
                <button
                  key={d}
                  type="button"
                  aria-pressed={on}
                  title={dayName(d)}
                  onClick={() => setHours({ ...hours, days: on ? hours.days.filter((x) => x !== d) : [...hours.days, d].sort() })}
                  className={`rounded-full px-3 py-1.5 text-sm font-medium ${
                    on
                      ? "bg-brand-600 text-white dark:bg-brand-500"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:hover:bg-slate-600"
                  }`}
                >
                  {dayName(d, "short")}
                </button>
              );
            })}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <Pick id="week-start" label="Weeks start on">
          <select id="week-start" className="input" value={week} onChange={(e) => setWeek(Number(e.target.value))}>
            {Array.from({ length: 7 }, (_, d) => (
              <option key={d} value={d}>
                {dayName(d)}
                {d === regionFirstDay() ? " (usual here)" : ""}
              </option>
            ))}
          </select>
        </Pick>
        <Pick id="english" label="WorkStation writes in">
          <select id="english" className="input" value={english} onChange={(e) => setEnglish(e.target.value)}>
            {data.english_options.map((o) => (
              <option key={o} value={o}>
                {o}
                {o === data.english_device ? " (usual here)" : ""}
              </option>
            ))}
          </select>
        </Pick>
        <button className="btn-primary" onClick={save} disabled={busy || !valid || (!changed && !onSaved)}>
          {busy ? "Saving…" : saveLabel}
        </button>
      </div>
      {hours.end <= hours.start && <p className="text-sm text-red-600 dark:text-red-400">The end needs to be after the start.</p>}
      {!hours.days.length && <p className="text-sm text-red-600 dark:text-red-400">Choose at least one working day.</p>}
      {msg && <p className={`text-sm ${msg.ok ? "text-teal-700 dark:text-teal-300" : "text-red-600 dark:text-red-400"}`}>{msg.text}</p>}
    </div>
  );
}
