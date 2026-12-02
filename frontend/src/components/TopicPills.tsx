import type { Thread, TopicKind } from "../api/types";
import { CLIENT_STYLE, KIND_ICON, KIND_LABEL, KIND_STYLE } from "../lib/topics";

/** Client, main topic and theme tags for a conversation. */
export default function TopicPills({ t, showTopic = true }: { t: Thread; showTopic?: boolean }) {
  const kind = (t.project_kind ?? "engagement") as TopicKind;
  const sameAsClient = t.client && t.project && t.project.toLowerCase().startsWith(t.client.toLowerCase());
  return (
    <>
      {t.client && !(showTopic && sameAsClient) && (
        <span className={`rounded px-1.5 py-0.5 ${CLIENT_STYLE}`} title="Client">
          {t.client}
        </span>
      )}
      {showTopic && t.project && (
        <span className={`rounded px-1.5 py-0.5 ${KIND_STYLE[kind]}`} title={`${KIND_LABEL[kind]} topic`}>
          <span aria-hidden>{KIND_ICON[kind]} </span>
          {t.project}
          <span className="sr-only"> ({KIND_LABEL[kind]})</span>
        </span>
      )}
      {t.themes?.map((th) => (
        <span key={th.id} className={`rounded px-1.5 py-0.5 ${KIND_STYLE.theme}`} title="Theme">
          <span aria-hidden># </span>
          {th.name}
        </span>
      ))}
    </>
  );
}
