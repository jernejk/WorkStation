import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import type { StatusInfo, UpdateInfo } from "../api/types";
import { api } from "../api/client";
import LoadProblem from "../components/LoadProblem";
import Markdown from "../components/Markdown";
import ReleaseNotes from "../components/ReleaseNotes";
import { UpdatePanel } from "../components/UpdateNow";
import { FeatureVideo, type FeatureVideoInfo } from "../components/FeatureVideo";
import { SummaryData, type TelemetryInfo } from "../components/UsageSummary";
import { ago, dateTime } from "../lib/format";
import { useApi } from "../lib/useApi";
import { releaseSections } from "../lib/releaseNotes";

/** Markdown split at its "## " headings. Whatever comes before the first heading (the intro) is dropped. */
function sectionsOf(markdown: string) {
  return markdown
    .split(/\n(?=## )/)
    .slice(1)
    .map((s) => {
      const [head, ...rest] = s.split("\n");
      return { title: head.replace(/^##\s+/, ""), body: rest.join("\n").trim() };
    });
}

/** CHANGELOG.md: the latest three versions, with older ones folded away. */
function Changelog() {
  const { data } = useApi<{ markdown: string }>("/api/changelog");
  if (!data?.markdown) return null;
  const versions = releaseSections(data.markdown);
  const version = (v: { title: string; body: string }) => (
    <div key={v.title}>
      <h3 className="mb-1 text-sm font-semibold text-slate-700 dark:text-slate-200">{v.title}</h3>
      <ReleaseNotes text={v.body} />
    </div>
  );
  return (
    <section className="space-y-3" aria-labelledby="changelog-h">
      <h2 id="changelog-h" className="text-lg font-semibold">
        Changelog
      </h2>
      <p className="text-sm muted">Key changes in each version, newest first.</p>
      <div className="card space-y-5 p-5">
        {versions.slice(0, 3).map(version)}
        {versions.length > 3 && (
          <details>
            <summary className="cursor-pointer text-sm font-semibold text-slate-700 dark:text-slate-200">
              Earlier versions <span className="font-normal muted">({versions.length - 3})</span>
            </summary>
            <div className="mt-3 space-y-5">{versions.slice(3).map(version)}</div>
          </details>
        )}
      </div>
    </section>
  );
}

/** ROADMAP.md, one card per section; "Done" starts folded away. The intro is skipped, and so is "Not doing", which stays in the repo. */
function Roadmap() {
  const { data } = useApi<{ markdown: string }>("/api/roadmap");
  if (!data?.markdown) return null;
  const sections = sectionsOf(data.markdown).filter((s) => s.title !== "Not doing");
  return (
    <section className="space-y-3" aria-labelledby="roadmap-h">
      <h2 id="roadmap-h" className="text-lg font-semibold">
        Roadmap
      </h2>
      <p className="text-sm muted">What's being built, what's next, and what's been done. Kept in ROADMAP.md and updated with every change.</p>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        {sections.map((s) =>
          s.title === "Done" ? (
            <details key={s.title} className="card p-5 xl:col-span-2">
              <summary className="cursor-pointer text-sm font-semibold text-slate-700 dark:text-slate-200">
                Done <span className="font-normal muted">({(s.body.match(/^- /gm) ?? []).length})</span>
              </summary>
              <div className="mt-3">
                <Markdown text={s.body} wide />
              </div>
            </details>
          ) : (
            <div key={s.title} className="card p-5">
              <h3 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">{s.title}</h3>
              <Markdown text={s.body} wide />
            </div>
          ),
        )}
      </div>
    </section>
  );
}

/** The newest feature video, to watch again (#204). */
function WatchAgain() {
  const { data } = useApi<{ video: FeatureVideoInfo | null }>("/api/whats-new/video");
  const [open, setOpen] = useState(false);
  if (!data?.video) return null;
  return (
    <div className="space-y-2">
      <button type="button" className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide the video" : `▶ Watch what's new in ${data.video.version}`}
      </button>
      {open && (
        <div className="max-w-3xl">
          <FeatureVideo video={data.video} />
        </div>
      )}
    </div>
  );
}

/** This version, and whether a newer one has been released (checked daily, or now). */
function Updates({ status, reload }: { status: StatusInfo | null; reload: () => void }) {
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fresh, setFresh] = useState<UpdateInfo | null>(null);
  const [saving, setSaving] = useState(false);
  const u = fresh ?? status?.update;
  const latest = u?.latest;

  async function setAuto(on: boolean) {
    setSaving(true);
    setError(null);
    try {
      await api.put("/api/settings/app", { auto_update: on });
      setFresh(await api.get<UpdateInfo>("/api/updates"));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function checkNow() {
    setChecking(true);
    setError(null);
    try {
      setFresh(await api.post<UpdateInfo>("/api/updates/check"));
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setChecking(false);
    }
  }

  return (
    <section id="updates" className="card scroll-mt-6 space-y-3 p-6 text-sm">
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Version and updates</h3>
      <div>
        You have version <span className="font-semibold">{status?.version}</span>.{" "}
        {u?.available && latest ? (
          <span className="font-semibold text-brand-700 dark:text-brand-300">
            Version {latest.version} is {u.ready && !u.update_now ? "ready" : "available"}.
          </span>
        ) : u?.checked_at && !u.error ? (
          "It's the latest."
        ) : null}
      </div>
      {u?.result?.ok && u.result.version === status?.version && u.result.from && (
        <div className="text-xs muted">Updated from {u.result.from}.</div>
      )}
      {u && <UpdatePanel u={u} onChange={setFresh} />}
      <WatchAgain />
      {u?.enabled && u.update_now !== "not_desktop" && (
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-0.5" checked={u.auto} disabled={saving} onChange={(e) => setAuto(e.target.checked)} />
          <span>
            Install updates by themselves
            <span className="block text-xs muted">
              Once a new version has downloaded, WorkStation installs it when it starts after you sign in to Windows, or after
              you've been away from your PC for 15 minutes. It takes under a minute, and What's new shows what changed.
            </span>
          </span>
        </label>
      )}
      {u?.enabled ? (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-secondary" onClick={checkNow} disabled={checking}>
            {checking ? "Checking…" : "Check now"}
          </button>
          <span className="text-xs muted">
            {u.checked_at ? `Checked ${ago(u.checked_at)}` : "Not checked yet"}; WorkStation checks for a new release once a day.
          </span>
        </div>
      ) : (
        <div className="text-xs muted">Checking for updates is turned off.</div>
      )}
      {(error || u?.error) && <div className="text-xs text-red-600 dark:text-red-400">Couldn't check: {error || u?.error}</div>}
    </section>
  );
}

/** The daily usage summary (#155): whether it's on, exactly what was last sent, and what would go next. */
function Usage() {
  const { data } = useApi<TelemetryInfo>("/api/telemetry");
  const [showNext, setShowNext] = useState(false);
  if (!data) return null;
  return (
    <section id="usage" className="card scroll-mt-6 space-y-3 p-6 text-sm">
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Usage summary</h3>
      <p className="leading-relaxed">
        {data.enabled
          ? "On. Once a day WorkStation sends its author counts for the day before, never names or content. A random installation ID links reports across days and survives updates."
          : "Off. WorkStation isn't counting anything and sends nothing. Any existing installation ID stays on this PC and is reused if reporting is turned back on."}{" "}
        Change it in{" "}
        <Link to="/settings#privacy" className="text-brand-700 underline dark:text-brand-300">
          Settings → Privacy
        </Link>
        .
      </p>
      {data.identity_error && <p role="alert" className="text-red-600 dark:text-red-400">{data.identity_error}</p>}
      {data.last ? (
        <details>
          <summary className="cursor-pointer">
            Last sent {ago(data.last.at)}, for {data.last.summary.day}
          </summary>
          <SummaryData summary={data.last.summary} />
        </details>
      ) : (
        <div className="text-xs muted">Nothing sent yet.</div>
      )}
      {data.next && (
        <div>
          <button type="button" className="btn-secondary" onClick={() => setShowNext((v) => !v)}>
            {showNext ? "Hide what would be sent" : "Show what would be sent"}
          </button>
          {showNext && (
            <>
              <p className="mt-2 text-xs muted">
                {data.next_goes
                  ? "Today so far (UTC). It goes tomorrow with the same installation ID and a new daily report ID."
                  : "Today so far (UTC). Today won't be sent: summaries start the day after it's turned on, or after the update that brought them."}
              </p>
              <SummaryData summary={data.next} />
            </>
          )}
        </div>
      )}
    </section>
  );
}

export default function AboutPage() {
  const { data, error, loadedAt, reload } = useApi<StatusInfo>("/api/status");
  const { hash } = useLocation();
  useEffect(() => {
    if (data && (hash === "#updates" || hash === "#usage")) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [data, hash]);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">About</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">What WorkStation is, how it handles data, what's changed and what's coming.</p>
      </div>
      <LoadProblem error={error} loadedAt={loadedAt} reload={reload} />
      <section className="card space-y-3 p-6 text-sm leading-relaxed">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">What this is</h3>
        <p>
          WorkStation brings Microsoft 365 email, Teams chats, calendar, meeting recaps and documents into one place, groups
          them by client and topic, and works out what needs attention, what's waiting on others, and what was promised. Every person
          and client works differently; this puts it all back into one consistent shape.
        </p>
      </section>
      <section className="card space-y-3 p-6 text-sm" aria-labelledby="project-links-h">
        <h2 id="project-links-h" className="text-sm font-semibold text-slate-700 dark:text-slate-200">Project and help</h2>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {[
            ["GitHub repository", "https://github.com/loryanstrant/WorkStation"],
            ["Getting started", "https://github.com/loryanstrant/WorkStation/blob/main/docs/getting-started.md"],
            ["Issues", "https://github.com/loryanstrant/WorkStation/issues"],
            ["Discussions", "https://github.com/loryanstrant/WorkStation/discussions"],
          ].map(([label, href]) => <a key={href} href={href} target="_blank" rel="noopener noreferrer" className="text-brand-700 underline dark:text-brand-300">{label} ↗</a>)}
        </div>
      </section>
      {data && <Updates status={data} reload={reload} />}
      <section className="card space-y-2 p-6 text-sm">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Your data</h3>
        <div>
          Earliest message: {dateTime(data?.earliest_item ?? null) || "—"} · Latest: {dateTime(data?.latest_item ?? null) || "—"}
        </div>
      </section>
      <section className="card space-y-2 p-6 text-sm leading-relaxed">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">How data is handled</h3>
        <ul className="list-disc space-y-1 pl-5">
          <li>Everything is stored in a Postgres database on this machine. The portal only listens on localhost.</li>
          <li>
            Microsoft 365 is read with the signed-in account's own permissions, the way you chose: Outlook straight from Microsoft with direct sign-in, or
            Work IQ through your own Logic App. Nothing is stored in Azure.
          </li>
          <li>WorkStation sends conversations, questions and attachments to the provider you choose in Settings → AI model.</li>
          <li>
            WorkStation changes nothing in Microsoft 365, apart from saving email drafts and posting Teams replies: both are off until you turn them on
            in Settings, and only happen when you click.
          </li>
          <li>Browser history comes only from the work Edge profiles listed in its settings, and stays on this machine.</li>
          <li>
            Excluded before storage: security-classified mail (SEC= markings), configured domains, personal mail, and
            automated mail bodies. Personal calendar blocks show only as "Private appointment". Obvious secrets are redacted.
          </li>
          <li>Once a day, usage counts and a random installation ID go to WorkStation's author, unless you turn reporting off (below). The ID links reports across days, not to your name or account.</li>
        </ul>
      </section>
      <Usage />
      <Changelog />
      <Roadmap />
      <section className="card flex items-center gap-4 p-6">
        <img src="/loryan-cyborg.png" alt="" className="h-16 w-16 rounded-full object-cover" />
        <div>
          <div className="eyebrow">Created by</div>
          <a href="https://www.loryanstrant.com" className="font-semibold text-brand-600 hover:underline dark:text-brand-400">
            Loryan Strant
          </a>
        </div>
      </section>
    </div>
  );
}
