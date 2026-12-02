import type { ClientConfig, ProjectConfig, TopicKind } from "../api/types";
import { useApi } from "./useApi";

export const KIND_LABEL: Record<TopicKind, string> = {
  engagement: "Engagement",
  opportunity: "Opportunity",
  theme: "Theme",
  event: "Event",
  internal: "Internal",
};

export const KIND_HINT: Record<TopicKind, string> = {
  engagement: "Delivery work for a client",
  opportunity: "Possible work, not won yet",
  theme: "A subject that cuts across clients, e.g. a product. Tagged, not assigned",
  event: "A conference, workshop or one-off",
  internal: "Work inside your own organisation",
};

export const KINDS = Object.keys(KIND_LABEL) as TopicKind[];

// Shape + word, never colour alone.
export const KIND_STYLE: Record<TopicKind, string> = {
  engagement: "bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300",
  opportunity: "bg-amber-50 text-amber-800 dark:bg-amber-900/30 dark:text-amber-200",
  theme: "border border-violet-300 text-violet-700 dark:border-violet-700 dark:text-violet-300",
  event: "bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300",
  internal: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
};

export const KIND_ICON: Record<TopicKind, string> = {
  engagement: "◆",
  opportunity: "◇",
  theme: "#",
  event: "◷",
  internal: "⌂",
};

export const CLIENT_STYLE = "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200";

/** Topics and clients for pickers. Suggestions aren't included until accepted. */
export function useTopics() {
  const { data: topics, reload: reloadTopics } = useApi<ProjectConfig[]>("/api/config/projects");
  const { data: clients, reload: reloadClients } = useApi<ClientConfig[]>("/api/config/clients");
  return {
    topics: topics ?? [],
    clients: clients ?? [],
    loaded: topics !== undefined && clients !== undefined,
    reload: () => Promise.all([reloadTopics(), reloadClients()]),
  };
}

/** <option>s for a topic picker: grouped by client, then themes and other topics. */
export function TopicOptions({
  topics,
  clients,
  includeThemes = true,
  prefix = "",
}: {
  topics: ProjectConfig[];
  clients: { id: number; name: string }[];
  includeThemes?: boolean;
  /** Prepended to each option's value (e.g. "t" when clients share the same picker). */
  prefix?: string;
}) {
  const active = topics.filter((t) => t.active && (includeThemes || t.kind !== "theme"));
  const byClient = clients
    .map((c) => ({ c, rows: active.filter((t) => t.client_id === c.id && t.kind !== "theme") }))
    .filter((g) => g.rows.length);
  const themes = active.filter((t) => t.kind === "theme");
  const other = active.filter((t) => t.kind !== "theme" && !clients.some((c) => c.id === t.client_id));
  const label = (t: ProjectConfig) => (t.kind === "engagement" ? t.name : `${t.name} (${KIND_LABEL[t.kind].toLowerCase()})`);
  return (
    <>
      {byClient.map(({ c, rows }) => (
        <optgroup key={c.id} label={c.name}>
          {rows.map((t) => (
            <option key={t.id} value={`${prefix}${t.id}`}>
              {label(t)}
            </option>
          ))}
        </optgroup>
      ))}
      {other.length > 0 && (
        <optgroup label="No client">
          {other.map((t) => (
            <option key={t.id} value={`${prefix}${t.id}`}>
              {label(t)}
            </option>
          ))}
        </optgroup>
      )}
      {themes.length > 0 && (
        <optgroup label="Themes">
          {themes.map((t) => (
            <option key={t.id} value={`${prefix}${t.id}`}>
              {t.name}
            </option>
          ))}
        </optgroup>
      )}
    </>
  );
}
