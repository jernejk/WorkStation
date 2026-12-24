import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AliasChoices, Field, PrivateAttr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class Subscription:
    provider: str
    model: str
    credential: str = field(repr=False)  # protected token or a reference to a protected login

    @property
    def enabled(self) -> bool:
        return bool(self.model and self.credential)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SAW_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://saw:saw@db:5432/saw"

    # Callback URL of the Logic App proxy in front of the Work IQ MCP connectors.
    # It carries a SAS signature, so it lives in .env only.
    proxy_url: str = ""
    graph_client_id: str = ""
    _graph_id: str = PrivateAttr(default="")

    @property
    def direct_outlook(self) -> bool:
        return bool(self._graph_id)

    @property
    def m365_connected(self) -> bool:
        return self.direct_outlook or bool(self.proxy_url)

    collect_interval_minutes: int = 15
    backfill_days: int = 14
    calendar_past_days: int = 7
    calendar_future_days: int = 14
    # Past meetings kept for work patterns (fetched once, a few weeks per run).
    calendar_history_days: int = 120
    # My working week, in local time, for focus time and after-hours work.
    work_start_hour: float = 8  # hours from midnight, on the hour or half hour (8.5 is 8:30)
    work_end_hour: float = 18
    work_days: list[int] = [0, 1, 2, 3, 4]  # Monday = 0
    mail_max_pages: int = 200
    chat_max_pages: int = 4
    recaps_per_run: int = 5
    files_every_hours: int = 3
    files_window_days: int = 30
    # OneDrive folders laid out as "<Client> - <Topic>" subfolders; folders starting with a skip
    # prefix (old clients) are ignored.
    onedrive_client_folders: list[str] = ["aaCLIENTS"]
    onedrive_skip_prefixes: list[str] = ["zLEGACY"]
    client_folders_every_hours: int = 6
    tasks_every_minutes: int = 30
    shared_files_per_run: int = 40
    shared_files_window_days: int = 90
    # Browser history: Edge profile folders (under browser_dir, Edge's "User Data", read in place) to
    # read. Empty = off. Only list work profiles; personal ones are never read.
    browser_dir: str = str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "User Data")
    browser_profiles: list[str] = []
    browser_every_minutes: int = 30
    browser_first_days: int = 30
    browser_retention_days: int = 120
    # Hosts never recorded (sign-in pages, redirects, trackers). Matched as host suffixes.
    browser_skip_hosts: list[str] = [
        "login.microsoftonline.com", "login.microsoft.com", "login.live.com", "login.windows.net", "aadcdn.msftauth.net",
        "microsoftonline-p.com", "account.activedirectory.windowsazure.com", "myapps.microsoft.com", "autologon.microsoftazuread-sso.com",
        "statics.teams.cdn.office.net", "res.cdn.office.net", "safelinks.protection.outlook.com", "doubleclick.net", "googleadservices.com",
        "localhost", "127.0.0.1",
    ]
    # OneNote: notebooks are read every notes_every_hours; pages changed in the window are kept.
    notes_every_hours: int = 6
    notes_window_days: int = 120
    notes_per_run: int = 40
    # People: job title, department and manager from the directory (Office 365 Users), refreshed every N days.
    people_every_hours: int = 24
    people_refresh_days: int = 14
    people_per_run: int = 80  # two lookups per person (profile and manager)
    # Viva Engage (saw/collect/engage.py): my Following feed and the whole network, every N minutes; the first
    # run goes back engage_first_days (Following) and engage_all_first_days (everything else).
    engage_enabled: bool = True
    engage_every_minutes: int = 30
    engage_first_days: int = 30
    engage_all_first_days: int = 14
    engage_max_pages: int = 20  # per feed per run, 20 threads a page
    engage_threads_per_run: int = 40  # threads read in full per run
    engage_thread_pages: int = 3
    engage_close_people: int = 15  # "the people I work with most": the top N by email and Teams
    analyse_per_run: int = 60
    llm_concurrency: int = 6
    analyse_window_days: int = 21
    # IANA name, e.g. "Europe/London". Empty (the default) means this device's own time zone.
    timezone: str = ""
    # The English the AI writes in, e.g. "British English". Empty (the default) means the one for this device's region.
    english: str = ""

    # Optional. Fine-grained GitHub token (Account permission "Plan: read-only") for Copilot premium credits.
    github_token: str = ""
    # The GitHub repository new versions are released from (owner/name). Its latest release's latest.json is read once a
    # day, over plain HTTPS, to say when a newer version is waiting; Update now downloads from the same release.
    # Empty = don't check.
    updates_repo: str = "loryanstrant/WorkStation"
    # Left in the data folder by the installer when it updates WorkStation: the version it replaced, for "What's new".
    upgrade_note_file: str = "upgraded-from.txt"
    # Update now (the desktop app): where a new version's files are downloaded and made ready, relative to the data
    # folder, and the app folder they go into (empty = the folder WorkStation.exe runs from; not the desktop app = off).
    updates_dir: str = "updates"
    app_dir: str = ""
    # Install a downloaded version by itself, without waiting for Update now: when WorkStation starts at sign-in, or
    # once this PC has been idle for a while with no collection running (saw/updates.py auto_update). The desktop
    # app only. Turned off in About → Version and updates.
    auto_update: bool = True
    # How keen the check that spots finished items in Asked of me is to say something's done (saw/followup_check.py
    # LEVELS): cautious, balanced or keen. Changed in Settings → Spotting finished items.
    done_check: str = "balanced"
    # Save email drafts WorkStation writes in my Outlook Drafts (saw/drafts.py, #194). Off until turned on in
    # Settings → Email drafts: until then a draft can be copied but nothing is written. Never sent either way.
    email_drafts: bool = False
    # Post Teams replies WorkStation drafted, after I've edited them and clicked Post (saw/drafts.py ``post``), in the
    # chat they answer. Off until turned on in Settings → Teams replies; until then a reply can only be copied.
    teams_post: bool = False
    # Schedule (saw/schedule.py, #11), Settings → Scheduling. Suggested dates and time estimates come from the analysis
    # either way; these only say whether they're shown.
    schedule_suggested_dates: bool = True
    schedule_time_estimates: bool = True
    # A Windows notification when a reminder falls due (it's in the app's Due now list either way).
    schedule_reminder_notifications: bool = True
    schedule_reminder_time: str = "09:00"  # the time a reminder on a day, with no time of its own, is for (local)
    # Book Focus time blocks on my own Outlook calendar through the Work IQ Calendar connector: no attendees, on my
    # click, logged in Done for you, with Undo. Off until turned on; until then Block time can find slots but not book.
    schedule_calendar_blocks: bool = False
    # While choosing a slot, read colleagues' free/busy (status only, in memory for two minutes, never stored).
    schedule_other_availability: bool = True
    schedule_block_title_detail: bool = False  # "Focus: <the item>" as a block's title, instead of "Focus time"
    # The item, who asked, links to the conversation and its files, and a Copilot prompt in the block's body (#11). Off by
    # default: the connector can't mark the event private, so people who can see my calendar's details could read it.
    schedule_block_details: bool = False
    schedule_block_minutes: int = 30  # a block's length when the item has no estimate
    schedule_block_horizon_days: int = 14  # how far ahead to look for a slot (no further than calendar_future_days)
    # The anonymous daily usage summary (saw/telemetry.py, PRIVACY.md): on unless turned off in Settings → Privacy.
    # SAW_TELEMETRY=false turns it off from the start; so does "off" in telemetry_file, which the installer
    # leaves in the data folder with /TELEMETRY=off. Turning it on or off in Settings wins over both.
    telemetry: bool = True
    telemetry_file: str = "telemetry.txt"
    telemetry_url: str = "https://stats.strant.com/api/t"
    # My organisation (saw/org.py, Settings → Your organisation): its name, the other email domains that count as
    # internal (my own sign-in domain always does) and partner organisations, each {"name": ..., "domains": [...]}.
    # These are the starting values until they're saved in the app. SAW_CRIME_INTERNAL_DOMAINS is the old name.
    org_name: str = ""
    internal_domains: list[str] = Field(
        default=[], validation_alias=AliasChoices("SAW_INTERNAL_DOMAINS", "SAW_CRIME_INTERNAL_DOMAINS", "internal_domains"))
    partners: list[dict] = []
    # People: when someone has no directory photo, show their organisation's icon, fetched from its own website
    # (saw/org_icons.py; never a third-party service). False = initials only, and no websites are contacted.
    org_icons: bool = True

    # Optional. Azure AI Foundry / Azure OpenAI v1 endpoint (Responses API).
    # Without these the analysis falls back to heuristics.
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_reasoning_effort: str = "low"
    # Background AI work (analysis, follow-up checks, learning, topic suggestions) on Azure's Flex tier: half price,
    # falling back to the default tier when Flex is busy or not offered (saw/llm_usage.py).
    llm_flex: bool = True

    projects_file: str = "config/projects.yaml"
    exclusions_file: str = "config/exclusions.yaml"

    # Switch all subscription fields at once. Azure defaults and its key stay separate.
    _subscription: Subscription | None = PrivateAttr(default=None)

    @property
    def active_model(self) -> str:
        sub = self._subscription
        return sub.model if sub else self.llm_model

    @property
    def llm_enabled(self) -> bool:
        if self._subscription:
            return self._subscription.enabled
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str) -> str:
        """Blank, or a name this machine doesn't know, means the device's own time zone (UTC if that can't be told)."""
        v = (v or "").strip()
        if v:
            try:
                ZoneInfo(v)
                return v
            except (ZoneInfoNotFoundError, ValueError):
                pass
        return device_timezone()

    @field_validator("english")
    @classmethod
    def _english(cls, v: str) -> str:
        """Blank means the English that matches this device's region."""
        return (v or "").strip() or device_english()


def device_locale() -> str:
    """This device's region setting, as "en-AU"; Windows' own setting where there is one, else the process locale."""
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(85)
        if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):  # type: ignore[attr-defined]
            return buf.value
    except Exception:  # noqa: BLE001 - not Windows
        pass
    import locale

    name = (locale.getlocale()[0] or "").replace("_", "-")
    return name if re.match(r"^[a-z]{2,3}-[A-Z]{2}", name) else ""


ENGLISH = {"AU": "Australian English", "NZ": "New Zealand English", "US": "American English", "CA": "Canadian English"}


def device_english() -> str:
    """The English the AI writes in: the device's region's own (Australian, New Zealand, American, Canadian), else British."""
    m = re.search(r"-([A-Z]{2})\b", device_locale())
    return ENGLISH.get(m.group(1) if m else "", "British English")


def device_timezone() -> str:
    """This device's time zone as an IANA name ("Europe/London"), mapped from Windows' own names where needed."""
    try:
        from tzlocal import get_localzone_name

        name = get_localzone_name()
        if name:
            ZoneInfo(name)
            return name
    except Exception:  # noqa: BLE001 - no tzlocal, or an unmappable zone: fall back rather than fail to start
        pass
    return "UTC"


settings = Settings()
