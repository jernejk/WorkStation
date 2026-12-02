import type { Status } from "../api/types";
import { STATUS_CLASS, STATUS_HINT, STATUS_LABEL, STATUS_SHAPE } from "../lib/format";

export default function StatusPill({ status }: { status: Status }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_CLASS[status]}`}
      title={STATUS_HINT[status]}
    >
      <span aria-hidden="true">{STATUS_SHAPE[status]}</span>
      {STATUS_LABEL[status]}
    </span>
  );
}