export type Source = "mail" | "chat" | "engage" | "recap";
/** Why a Viva Engage thread is here: I'm in it, it's about my work, or people I work with are. */
export type EngageWhy = "me" | "topic" | "interest" | "people";
export type Status = "waiting_on_me" | "waiting_on_others" | "fyi" | "done" | "acknowledged" | "dismissed" | "unknown";

export interface Person {
  name?: string | null;
  email?: string | null;
}

export interface Ask {
  text: string;
  from?: string | null;
  who?: string | null;
  due?: string | null;
  /** Set when I've put the item aside (done, no longer needed, on hold); absent while it's open. */
  state?: ItemState | "merged" | "tidied";
  /** The analysis's rough time for it (15–120 minutes), and whether it needs focus (Schedule). */
  minutes?: number | null;
  focus?: boolean | null;
}

export interface Thread {
  key: string;
  source: Source;
  title: string | null;
  last_ts: string | null;
  first_ts: string | null;
  item_count: number;
  last_from_me: boolean;
  last_sender: string | null;
  participants: Person[];
  web_url: string | null;
  automated: boolean;
  /** Viva Engage: the community (or storyline) it's in. */
  place?: string | null;
  why?: EngageWhy[];
  project_id: number | null;
  project: string | null;
  project_locked: boolean;
  project_kind: TopicKind | null;
  client_id: number | null;
  client: string | null;
  client_locked: boolean;
  themes: { id: number; name: string }[];
  status: Status;
  status_locked: boolean;
  summary: string | null;
  asks: Ask[];
  my_commitments: Ask[];
  their_commitments: Ask[];
  decisions: string[];
  importance: number;
  analysis_source: "llm" | "heuristic" | null;
  /** Its next reminder or block, for the pill on the card. */
  scheduled?: ScheduledPill | null;
}

export interface ThreadItem {
  id: string;
  source: Source;
  ts: string;
  sender_name: string | null;
  sender_email: string | null;
  from_me: boolean;
  title: string | null;
  body: string | null;
  web_url: string | null;
  automated: boolean;
}

export interface CalEvent {
  id: string;
  subject: string | null;
  start: string;
  end: string;
  all_day: boolean;
  /** A timed booking longer than 10 hours (often days or weeks): shown like an all-day event, never as a meeting. */
  background: boolean;
  cancelled: boolean;
  online: boolean;
  join_url: string | null;
  organizer: string | null;
  attendees: (Person & { response?: string })[];
  attendee_count: number;
  location: string | null;
  show_as: string | null;
  response: string | null;
  web_link: string | null;
  personal: boolean;
  project_id: number | null;
  project: string | null;
  client_id: number | null;
  client: string | null;
  recap_status: string | null;
  recap_thread: string | null;
  context?: Thread[];
  organised_by_me: boolean;
  /** Nobody else invited: a reminder, travel or focus time. */
  solo: boolean;
  /** Who's coming, by organisation, excluding me. External first. */
  /** Who's coming by organisation: clients and others outside first, then partners, then my own organisation. */
  attendee_orgs: { name: string; count: number; internal: boolean; partner?: boolean }[];
  others_count: number;
}

export interface TodayCounts {
  needs_me: number;
  waiting_on_others: number;
  asks_of_me: number;
  my_commitments: number;
  their_commitments: number;
  meetings: number;
  meetings_left: number;
  meeting_minutes_left: number;
  recent: number;
  tomorrow?: number;
  tasks: number;
  tasks_due: number;
  tasks_overdue: number;
}

export interface Today {
  date: string;
  counts: TodayCounts;
  agenda: CalEvent[];
  tomorrow: CalEvent[];
  needs_me: Thread[];
  waiting_on_others: Thread[];
  recent: Thread[];
}

export type TopicKind = "engagement" | "opportunity" | "theme" | "event" | "internal";

export interface ProjectSummary {
  id: number;
  name: string;
  kind: TopicKind | "client" | null;
  client_id: number | null;
  client?: string | null;
  description: string | null;
  domains?: string[];
  topic_ids?: number[];
  active_threads: number;
  waiting_on_me: number;
  waiting_on_others: number;
  last_activity: string | null;
  last_title: string | null;
  next_meeting: { subject: string; start: string } | null;
  top_people: string[];
  sources: Record<string, number>;
  docs: number;
  tasks?: number;
}

export interface DecisionRef extends LoopRef {
  decided_at: string | null;
}

export interface LoopRef {
  text: string;
  thread: string;
  title: string | null;
  ts: string | null;
  from?: string | null;
  who?: string | null;
  due?: string | null;
}

export type Verdict = "overdue" | "did_it_happen" | "done" | "not_needed" | "on_hold" | "duplicate_of";

/** One piece of evidence behind a suggestion: a message, a meeting, or the item itself. */
export interface Evidence {
  kind?: string;
  quote: string;
  who?: string | null;
  when?: string | null;
  ts?: string | null;
  thread_key?: string | null;
  title?: string | null;
}

export interface Proposal {
  verdict: Verdict | string;
  reason: string;
  evidence?: Evidence[];
  confidence?: "high" | "medium" | "low" | null;
  /** For on hold: what it's waiting for. */
  condition?: string | null;
  duplicate_of?: number | null;
  duplicate_text?: string | null;
}

export interface AskRef extends LoopRef {
  /** The item's own id, for marking just this item done, not needed or on hold. */
  id: number;
  state: ItemState | "proposed";
  source: Source;
  status: Status;
  project_id: number | null;
  project: string | null;
  client_id: number | null;
  client: string | null;
  /** Whether Copilot Chat or Cowork could help (asks and my promises only). */
  copilot?: "chat" | "cowork" | null;
  /** What WorkStation suggests about it (state "proposed"): a question (overdue, did a meeting happen) or what the
   * evidence says (looks done, not needed, on hold, or the same as another item). Quotes come from the evidence. */
  proposal?: Proposal | null;
  check_notice?: { kind: "invalid" } | { kind: "older_prompt" } | { kind: "meeting_cancelled"; source: Evidence };
  /** The same piece of work, said elsewhere and merged into this one. */
  similar?: { id: number; text: string; thread: string; title: string | null }[];
  /** The analysis's rough time for it (15–120 minutes), and whether it needs focus (Schedule). */
  minutes?: number | null;
  focus?: boolean | null;
}

/** An item WorkStation took off the lists (tidied, or merged into another), with the log entry to undo. */
export interface TidiedRef extends AskRef {
  reason: string | null;
  action_id: number | null;
  at: string | null;
  merged_into?: { id: number; text: string; thread: string };
}

export type ItemState = "open" | "done" | "not_needed" | "on_hold";
export type HiddenCounts = Record<"done" | "not_needed" | "on_hold", number>;

/** One entry in Done for you: something done to an item, by WorkStation or by me. */
export interface ActionEntry {
  id: number;
  at: string;
  actor: "workstation" | "me";
  action: "tidied" | "merged" | "proposed" | "confirmed" | "undone" | "changed" | "explained" | "switched" | "drafted" | "posted" | "booked" | "unbooked";
  /** What it's about: an item ("followup"), or WorkStation switching the AI model ("ai_model", with `subject`). */
  kind: string;
  subject: { kind: string; from?: string | null; to?: string | string[]; account?: string; mode?: string; subject?: string; thread_key?: string | null; title?: string | null; web_url?: string | null; text?: string; about?: string | null; message_id?: string | null;
    /** A block of time on my calendar (kind "calendar_block"). */
    event_id?: string; item_id?: number; start?: string; end?: string; event_title?: string | null } | null;
  /** For a suggestion: how keen the done-check was, and how sure the AI model was. */
  check?: { level: DoneCheckLevel; confidence: "high" | "medium" | "low" | null } | null;
  from_state: string | null;
  to_state: string | null;
  reason: string | null;
  evidence: { quote: string; who?: string | null; when?: string | null; thread_key?: string | null; title?: string | null }[];
  note: string | null;
  about_id: number | null;
  /** The entry that undid this one, if any. */
  undone_by: number | null;
  can_undo: boolean;
  item: {
    id: number | null;
    text: string;
    list: "asks" | "mine" | "theirs";
    list_label: string;
    /** Null when the conversation has gone. */
    thread: string | null;
    title: string | null;
    source: Source | null;
    state: string | null;
    /** No longer listed by the latest analysis, or no longer exists at all. */
    gone: boolean;
    exists: boolean;
  };
}

export interface ActionsResponse {
  actions: ActionEntry[];
  total: number;
  has_more: boolean;
}

export interface AsksResponse {
  asks: AskRef[];
  mine: AskRef[];
  theirs: AskRef[];
  /** Items left off each list because I marked them done, not needed or on hold. */
  hidden: Record<"asks" | "mine" | "theirs", HiddenCounts>;
  /** Items WorkStation took off each list ("Tidied for you"). */
  tidied?: Record<"asks" | "mine" | "theirs", TidiedRef[]>;
  /** How keen the done-check is (Settings), and which confidences Done all takes. */
  done_check?: { level: DoneCheckLevel; confirm_all: ("high" | "medium" | "low")[] };
}

export type DoneCheckLevel = "cautious" | "balanced" | "keen";

/** An email or Teams reply WorkStation's AI wrote for one conversation, to edit, copy, save to Outlook Drafts or post. */
export interface EmailDraft {
  mode: "reply" | "reply_all" | "new" | "teams";
  subject: string;
  body: string;
  to: string[];
  reply_to: string | null;
  thread: string;
  /** Settings → Email drafts is on, so it can be saved in Outlook. */
  can_save: boolean;
  /** Settings → Teams replies is on, so a Teams reply can be posted. */
  can_post: boolean;
}

/** A Teams reply WorkStation posted on your click. */
export interface TeamsPosted {
  posted: boolean;
  action_id: number;
  web_url: string | null;
  /** Until when Undo works (null: Teams didn't say which message it was). */
  undo_until: string | null;
}

/** Check what I've done (#191): the background run, and what it found. */
export interface FollowupCheckJob {
  status: "idle" | "running" | "done";
  step: "rules" | "checking" | null;
  done: number;
  total: number;
  started_at: string | null;
  finished_at: string | null;
  outcome: {
    level: DoneCheckLevel;
    rules: { tidied?: number; overdue?: number; did_it_happen?: number; met?: number; merged?: number };
    checked: number;
    invalid?: number;
    proposed: number;
    duplicates: number;
    waiting: number;
    failed: number;
    error: string | null;
    no_model: boolean;
  } | null;
}

export interface ProjectDetail {
  id: number;
  name: string;
  kind: TopicKind | "client" | null;
  description: string | null;
  client_id: number | null;
  client: string | null;
  topics?: { id: number; name: string; kind: TopicKind; active: boolean }[];
  summary: ProjectSummary;
  parked: string[];
  threads: Thread[];
  events: CalEvent[];
  people: { email: string; name: string; threads: number; sources: Record<string, number> }[];
  loops: { asks: AskRef[]; mine: AskRef[]; theirs: AskRef[]; decisions: DecisionRef[] };
  files: DocFile[];
  tasks: TaskItem[];
  copilot?: CopilotSession[];
}

export interface FileShareRef {
  thread: string;
  title: string | null;
  shared_by: string | null;
  shared_at: string | null;
  how: "attachment" | "link" | "teams";
}

export interface DocFile {
  id: string;
  source: "onedrive" | "sharepoint" | "mail" | "link";
  name: string;
  web_url: string | null;
  modified_at: string | null;
  modified_by: string | null;
  is_folder: boolean;
  project_id: number | null;
  client_id?: number | null;
  /** folder: in my client folders · shared: in a conversation · search: found by searching the topic */
  origin?: "folder" | "shared" | "search";
  folder_path?: string | null;
  size?: number | null;
  shares?: FileShareRef[];
}

export interface TaskItem {
  id: string;
  source: "planner" | "todo";
  title: string;
  container: string | null;
  flagged_email: boolean;
  notes: string | null;
  status: "open" | "in_progress" | "completed";
  percent_complete: number;
  priority: "urgent" | "important" | "normal" | "low";
  due_at: string | null;
  created_at: string | null;
  completed_at: string | null;
  web_url: string | null;
  project_id: number | null;
  project: string | null;
  client_id: number | null;
  client: string | null;
}

export interface PersonRow {
  city?: string | null;
  country?: string | null;
  /** Settings → Your organisation: internal, a partner, or anyone else outside (clients included). */
  org?: "internal" | "partner" | "external" | "unknown";
  /** My organisation's name, the partner's, or (for anyone else) their client's name or a guess from their domain. */
  org_name?: string | null;
  internal?: boolean;
  email: string;
  name: string;
  domain: string;
  inbound: Record<string, number>;
  outbound: Record<string, number>;
  messages: number;
  threads: number;
  preferred_channel: Source | null;
  projects: string[];
  last_ts: string | null;
  title?: string | null;
  department?: string | null;
  company?: string | null;
  office?: string | null;
  manager?: string | null;
  external?: boolean;
}

export interface RunInfo {
  failed_sources: string[];
  sign_in_required: boolean;
  id: number;
  trigger: string;
  status: string;
  requested_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  stats: Record<string, number>;
  error: string | null;
}

export interface UpdateInfo {
  current: string;
  enabled: boolean;
  folder_url: string | null;
  checked_at: string | null;
  error: string | null;
  latest: {
    version: string;
    title: string | null;
    published: string | null;
    installer: string;
    installer_url: string | null;
    notes: string | null;
    manifest?: string | null;
    full?: boolean;
  } | null;
  available: boolean;
  /** Update now: null if it can install the latest version; otherwise why not (then it's the installer). */
  update_now: null | "not_desktop" | "none" | "full" | "no_manifest" | "failed";
  download: { state: "idle" | "downloading" | "ready" | "error"; version: string | null; done: number; total: number; error: string | null } | null;
  ready: { version: string; bytes: number; downloaded: number; changes: number; removed: number } | null;
  /** The last Update now, as the launcher left it: ok is null while the new version starts. */
  result: { version: string; from: string; ok: boolean | null; error: string | null; at: string } | null;
  /** The last Update now of the latest version failed: in plain words, and whether Update now is worth trying again. */
  failure: { kind: "busy" | "didnt_start" | "other"; message: string; retry: boolean; tries: number; detail: string } | null;
  /** A downloaded version installs by itself at a quiet moment (at sign-in, or after 15 minutes idle). */
  auto: boolean;
}

export interface StatusInfo {
  version: string;
  me: { name: string; email: string; title: string; given: string } | null;
  proxy_configured: boolean;
  llm: { enabled: boolean; model: string | null };
  interval_minutes: number;
  last_run: RunInfo | null;
  running_run: RunInfo | null;
  queued_run: RunInfo | null;
  counts: { items: number; threads: number; events: number; projects: number };
  earliest_item: string | null;
  latest_item: string | null;
  update: UpdateInfo;
  /** The daily AI model check, only when it needs the person (an expired Azure sign-in). */
  ai_check?: { reason: "signin"; note: string | null } | null;
  /** Only when collection has stopped working (GH#27): signed out of Microsoft 365, or failing another way. */
  collection?: CollectionHealth | null;
}

export interface CollectionHealth {
  kind: "signin" | "failing";
  failed_runs: number;
  since: string | null;
  last_success: string | null;
  error: string;
  portal: string | null;
}

export interface ProjectConfig {
  id: number;
  name: string;
  domains: string[];
  keywords: string[];
  active: boolean;
  kind: TopicKind;
  client_id: number | null;
  description: string | null;
  suggested: boolean;
}

export interface ClientConfig {
  id: number;
  name: string;
  domains: string[];
  keywords: string[];
  active: boolean;
}

/** An organisation I work alongside that isn't a client. */
export interface Partner {
  name: string;
  domains: string[];
}

/** My organisation (Settings → Your organisation). */
export interface OrgConfig {
  name: string;
  name_saved: string | null;
  name_suggested: string | null;
  name_source: "saved" | "directory" | "domain" | null;
  /** My sign-in domain: always internal. */
  my_domain: string | null;
  /** The other internal domains. */
  internal_domains: string[];
  all_internal: string[];
  partners: Partner[];
  checked: boolean;
}

export interface ManagerPerson {
  name: string;
  email: string | null;
  title: string | null;
}

/** My manager: the one I picked in Settings, else the directory's. */
export interface ManagerView {
  picked: ManagerPerson | null;
  directory: ManagerPerson | null;
  current: ManagerPerson | null;
  source: "settings" | "directory" | null;
}

export interface TopicSuggestion extends ProjectConfig {
  client: string | null;
  suggestion: {
    reason?: string;
    examples?: string[];
    /** The example conversations' titles and sources, to name them on the card. */
    example_threads?: { key: string; title: string | null; source: string | null }[];
    new_client?: { name: string; domains: string[] } | null;
  };
}

export interface TopicsOverview {
  projects: ProjectSummary[];
  clients: ProjectSummary[];
  suggestions: TopicSuggestion[];
  unassigned: ProjectSummary;
  /** WorkStation stops suggesting topics while this many are waiting to be reviewed. */
  max_pending: number;
}

/** What a Find topics now run found (saw/topics.py suggest). */
export interface TopicFindOutcome {
  result: "suggested" | "nothing_new" | "waiting" | "too_few" | "failed" | "no_model";
  suggested: number;
  waiting?: number;
  conversations?: number;
  needed?: number;
  days?: number;
  error: string | null;
}

export interface TopicFind {
  status: "idle" | "running" | "done";
  started_at: string | null;
  finished_at: string | null;
  outcome: TopicFindOutcome | null;
}

export interface HistoryState {
  days: number;
  requested_at: string;
  target: string;
  status: "running" | "done" | "cancelled" | "error";
  phase: "mail" | "discover" | "chats" | "done";
  mail_floor: string;
  discover_floor: string;
  chats_done: number;
  chats_total: number;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
  errors: number;
  consecutive_errors: number;
  last_error: string | null;
  stats: Record<string, number>;
  progress: { mail: number; discover: number; chats: number };
}

export interface SearchConversation {
  key: string;
  snippet: string;
  match: "message" | "summary";
  hits: number;
  rank: number;
  item_ts: string | null;
  item_sender: string | null;
  thread: Thread;
}

export interface SearchPerson {
  name: string | null;
  email: string;
  count: number;
  last_ts: string | null;
}

export interface SearchResults {
  query: string;
  took_ms: number;
  total_conversations: number;
  conversations: SearchConversation[];
  meetings: { snippet: string; event: CalEvent }[];
  /** Stored files and documents opened in my work browser (id "web:…", source "browser"). */
  files: (DocFile & { project: string | null; opened_at: string | null; opened_visits: number })[];
  notes: SearchNote[];
  people: SearchPerson[];
  copilot?: CopilotSession[];
}

/** One of my Copilot Chat conversations or Cowork tasks (titles and summaries only), from the Edge extension. */
export interface CopilotSession {
  id: string;
  kind: "chat" | "cowork";
  title: string | null;
  summary: string | null;
  agent: string | null;
  state: string | null;
  url: string | null;
  started_at: string | null;
  updated_at: string | null;
  project_id: number | null;
  project: string | null;
  client_id: number | null;
  client: string | null;
  themes?: { id: number; name: string }[];
}

export interface CopilotSessionList {
  sessions: CopilotSession[];
  last_seen: string | null;
  total: number;
}

export interface SearchNote {
  id: string;
  title: string;
  web_url: string | null;
  /** "Notebook › Section" */
  where: string;
  modified_at: string | null;
  snippet: string;
  project: string | null;
}

/** Pace through a monthly credit allowance, worked out by the API. */
export interface CreditPace {
  percent_used?: number;
  percent_of_period?: number | null;
  reset_date?: string | null;
  period_start?: string;
  days_left?: number;
  per_day?: number;
  projected?: number;
  on_track?: boolean;
  runs_out_on?: string;
  history?: { date: string; used: number }[];
}

export interface CoworkUsage extends CreditPace {
  reported: boolean;
  /** The shared policy your Cowork credits come out of. */
  group?: { name: string | null; consumed: number; limit: number; remaining: number };
  /** Your own credits this period; limit null means no individual cap. */
  me?: { consumed: number; limit: number | null } | null;
  me_share?: number;
  /** My credits per day: Microsoft's figure, or worked out from my total where Microsoft has none. */
  me_daily?: { date: string; credits: number; source?: "microsoft" | "worked_out" }[];
  /** Use between two reports that can't be split by day (Microsoft gave no figures for those days). */
  me_unsplit?: { from: string; to: string; days: number; credits: number }[];
  as_of?: string | null;
  tenant_id?: string | null;
  received_at?: string;
  me_received_at?: string | null;
  /** The extension version that last reported (none before 1.3.0), and the one this WorkStation ships. */
  extension_version?: string | null;
  extension_latest?: string | null;
  extension_outdated?: boolean;
  /** Desktop app only: the folder it keeps the extension in, up to date, for Load unpacked. */
  extension_folder?: string | null;
}

export interface CopilotUsage extends CreditPace {
  configured: boolean;
  login?: string;
  plan?: string | null;
  orgs?: string[];
  unlimited?: boolean;
  entitlement?: number | null;
  remaining?: number | null;
  used?: number | null;
  percent_remaining?: number | null;
  overage_permitted?: boolean;
  overage_count?: number;
  fetched_at?: string;
  checked_at?: string;
  error?: string | null;
  /** GitHub refused the saved token (not just unreachable): a new one is needed. */
  token_rejected?: boolean;
}

export type FileOrigin = "folder" | "shared" | "search" | "opened" | "note";
export type FileKind = "word" | "excel" | "powerpoint" | "pdf" | "image" | "video" | "loop" | "note" | "other";

export interface FileEntry {
  id: string;
  name: string;
  url: string | null;
  type: FileKind;
  origins: FileOrigin[];
  source: string;
  folder_path: string | null;
  client_id: number | null;
  client: string | null;
  project_id: number | null;
  project: string | null;
  modified_at: string | null;
  modified_by: string | null;
  shared_count: number;
  shared_at: string | null;
  shared_by: string | null;
  shared_in: string | null;
  shared_thread: string | null;
  opened_at: string | null;
  opened_visits: number;
  last_activity: string | null;
  excerpt?: string;
  /** Where it lives in SharePoint or OneDrive, e.g. "ClientWork/Advisory/Meridian/Q7 Transformation". */
  location?: string | null;
  tag_reason?: FileTagReason | null;
  topic_locked?: boolean;
  /** A stored file (not a browser-only page or a note): its client and topic can be changed. */
  editable?: boolean;
}

export type FileTagReason = "manual" | "folder" | "name" | "location" | "conversation";

export interface FilesResult {
  total: number;
  files: FileEntry[];
  facets: { origin: Record<string, number>; type: Record<string, number> };
}

export interface PrepSource {
  type: "conversation" | "file" | "note" | "meeting";
  key?: string;
  title?: string | null;
  name?: string | null;
  url?: string | null;
  start?: string;
}

/** Briefs saved before source references contain plain strings. */
export type PrepPoint = string | { text: string; ref: string | null };

export interface Prep {
  model?: boolean;
  event_id: string;
  subject: string | null;
  start: string;
  generated_at: string;
  brief: {
    invitation?: string | null;
    earlier?: { ref: string; summary: string }[];
    headline: string;
    context: string;
    people: { name: string; role: string; note: string; new: boolean }[];
    open_loops: { text: string; owner: string; ref: string | null }[];
    talking_points: PrepPoint[];
    watch_outs: string[];
    documents: { ref: string; why: string }[];
    before: PrepPoint[];
  };
  sources: Record<string, PrepSource>;
  counts: Record<string, number>;
}

export interface PatternKpis {
  meeting_hours_per_week: number | null;
  unanswered_hours_per_week: number | null;
  focus_hours_per_week: number | null;
  deep_focus_blocks: number;
  after_hours_share: number | null;
  messages_per_day: number;
  working_days: number;
  calendar_days: number;
  days_away: number;
  days_onsite: number;
}

export interface ReplyStats {
  count: number;
  median_minutes?: number;
  median?: string;
  within_hour?: number;
  within_day?: number;
}

export interface Patterns {
  period: { from: string; to: string; weeks: number };
  work_hours: { start: number; end: number; days: number[] };
  coverage: { calendar_from: string | null; calendar_partial: boolean; browser_from: string | null };
  kpis: PatternKpis;
  previous: PatternKpis;
  meetings: {
    count: number;
    hours: number;
    unanswered_count: number;
    unanswered_hours: number;
    organised_by_me: number;
    with_external: number;
    outside_hours: number;
    back_to_back: number;
    average_minutes: number | null;
    by_client: { name: string; hours: number }[];
    by_topic: { name: string; hours: number }[];
  };
  focus: { hours: number; deep_blocks: number; fragmented_hours: number; share_of_work_hours: number };
  messages: { sent: number; by_channel: Record<string, number>; after_hours: Record<string, number>; evenings: number; weekend_days: number };
  day: { typical_start: string | null; typical_end: string | null };
  heatmap: { sent: number[][]; meeting_minutes: number[][] };
  replies: { all: ReplyStats; by_channel: Record<string, ReplyStats>; by_person: ({ email: string; name: string } & ReplyStats)[] };
  weekly: { week: string; calendar: boolean; meeting_hours: number | null; focus_hours: number | null; messages: number; after_hours: number }[];
  browser: { sites: { domain: string; kind: string; visits: number; minutes: number }[]; kinds: { kind: string; visits: number; share: number }[] };
}

export interface PlateTotals {
  added: number;
  back: number;
  cleared: number;
  cleared_me: number;
  cleared_workstation: number;
  by_reason: Record<string, number>;
  open_start: number | null;
  open_end: number | null;
  change: number | null;
}

/** Things on your plate (GET /api/patterns/plate). Day numbers are null before tracking started. */
export interface Plate {
  period: { from: string; to: string; weeks: number };
  lists: "me" | "theirs" | "all";
  tracking_from: string | null;
  partial: boolean;
  days: { day: string; working: boolean; added: number | null; back: number | null; cleared_me: number | null; cleared_workstation: number | null; open: number | null }[];
  totals: PlateTotals & { open_now: number };
  previous: PlateTotals | null;
}

/** Settings → AI model (GET/PUT /api/settings/model). The API key itself is never returned. */
export interface ModelConfig {
  base_url: string;
  model: string;
  reasoning_effort: string;
  api_key_set: boolean;
  api_key_hint: string | null;
  sources: Record<"base_url" | "model" | "reasoning_effort" | "api_key", "env" | "saved">;
  enabled: boolean;
  key_encrypted: boolean;
  efforts: string[];
}

export interface ModelTest {
  ok: boolean;
  message: string;
  seconds: number | null;
}

export interface AzureUsage extends CreditPace {
  signed_in: boolean;
  subscription?: string | null;
  subscription_name?: string | null;
  credit_set?: number | null;
  currency?: string;
  fetched_at?: string;
  error?: string | null;
  groups?: { name: string; cost: number }[];
  station_groups?: string[];
  budget?: { name: string; amount: number; spent: number | null } | null;
  used?: number;
  station?: number;
  other?: number;
  forecast?: number;
  credit?: number | null;
  total?: number;
  remaining?: number;
}
/** A reminder (kept in WorkStation only) or a block of time booked on my own calendar (Schedule). */
export interface ScheduledItem {
  id: number;
  kind: "remind" | "block";
  thread: string;
  followup_id: number | null;
  title: string | null;
  note: string | null;
  person: string | null;
  start: string;
  end: string | null;
  tz: string | null;
  state: "booking" | "pending" | "done" | "cancelled";
  source: string | null;
  /** A reminder whose time has come. */
  due: boolean;
  /** A block that's over. */
  past: boolean;
  notified: boolean;
  event_link: string | null;
  event_title: string | null;
  /** Until when a fresh booking can be undone. */
  undo_until: string | null;
  /** In GET /api/schedule: the conversation's own link and channel, for Open in Teams or Outlook. */
  web_url?: string | null;
  channel?: Source | null;
}

/** The pill on a conversation's card: its next reminder or block. */
export interface ScheduledPill {
  id: number;
  kind: "remind" | "block";
  start: string;
  end: string | null;
  due: boolean;
}

export interface SchedulePerson {
  name: string;
  email: string;
  org: "internal" | "partner" | "external" | "unknown";
  org_name: string | null;
  /** Their free/busy can be read: someone in my organisation. */
  checkable: boolean;
  /** The person the item is with: chosen to start with. */
  default: boolean;
}

/** A date the conversation points to ("after the holidays"), with the words it came from. */
export interface ScheduleSuggestion {
  basis: "cue" | "due";
  at: string;
  day: string;
  assumed: boolean;
  why: string | null;
  words: string | null;
  quote?: string | null;
  who?: string | null;
  from_me?: boolean | null;
  said_at?: string | null;
  action?: string | null;
  item?: string | null;
}

/** GET /api/schedule/options: everything the Schedule panel needs, without asking anyone anything. */
export interface ScheduleOptions {
  thread: string;
  followup_id: number | null;
  title: string | null;
  note: string | null;
  person: string | null;
  tz: string;
  /** "09:00" */
  reminder_time: string;
  now: string;
  suggestion: ScheduleSuggestion | null;
  presets: { key: "tomorrow" | "next_week"; label: string; at: string }[];
  /** A reminder already set for it. */
  pending: ScheduledItem | null;
  block: {
    can_book: boolean;
    /** Why Book is off: the setting, the connector refused a block with no one invited, or not connected yet. */
    off_reason: null | "setting" | "unsupported" | "not_connected";
    unsupported: string | null;
    minutes: number;
    focus: boolean;
    estimated: boolean;
    lengths: number[];
    title: string;
    details: boolean;
    /** Colleagues' availability can be checked. */
    availability: boolean;
    people: SchedulePerson[];
    max_people: number;
    due: string | null;
  };
  show: { suggestions: boolean; estimates: boolean };
}

export type PersonAvailability = "free" | "tentative" | "busy" | "away" | "outside_hours" | "unknown";

export interface ScheduleSlot {
  start: string;
  end: string;
  reason: { kind: "before" | "after" | "first_thing" | "longest" | "free"; at: string | null };
  people: Record<string, PersonAvailability>;
  everyone_free: boolean;
}

export interface ScheduleSlots {
  slots: ScheduleSlot[];
  availability: "none" | "ok" | "off" | "unavailable";
  checked: string[];
  not_shared: string[];
  due: string | null;
  minutes: number;
}

export interface BlockBooked {
  item: ScheduledItem;
  action_id: number;
  undo_until: string | null;
  warnings: string[];
}

/** GET /api/schedule: reminders due now, and what's still to come. */
export interface ScheduleLists {
  due: ScheduledItem[];
  upcoming: ScheduledItem[];
  later: { key: string; label: string; at: string }[];
  notifications: boolean;
}

/** Settings → Scheduling (part of GET /api/settings/app). */
export interface ScheduleSettings {
  suggested_dates: boolean;
  time_estimates: boolean;
  reminder_notifications: boolean;
  calendar_blocks: boolean;
  other_availability: boolean;
  block_title_detail: boolean;
  block_details: boolean;
  reminder_time: string;
  block_minutes: number;
  block_horizon_days: number;
  block_minutes_options: number[];
  horizon_options: number[];
  /** How far ahead WorkStation reads my calendar: Look ahead can't go further. */
  calendar_days: number;
}
