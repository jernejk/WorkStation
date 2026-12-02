import { Fragment } from "react";

const START = "\u0002";
const STOP = "\u0003";

/** Renders search snippets: text between the server's markers becomes <mark>. Never raw HTML. */
export default function Highlight({ text, className }: { text: string; className?: string }) {
  const parts = text.split(START);
  return (
    <span className={className}>
      {parts.map((part, i) => {
        if (i === 0) return <Fragment key={i}>{part.split(STOP).join("")}</Fragment>;
        const [hit, ...rest] = part.split(STOP);
        return (
          <Fragment key={i}>
            <mark className="rounded-sm bg-amber-200/80 px-0.5 text-inherit dark:bg-amber-400/30 dark:text-amber-100">{hit}</mark>
            {rest.join("")}
          </Fragment>
        );
      })}
    </span>
  );
}
