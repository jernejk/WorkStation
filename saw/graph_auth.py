"""One delegated Outlook sign-in. Never use the Azure deployment account for mail."""

import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

import msal
from msal.oauth2cli.authcode import AuthCodeReceiver

from . import secret
from .config import settings
from .db import SessionLocal
from .mcp import McpError
from .models import SyncState
from .state import get_state, set_state

PUBLISHED_CLIENT_ID = ""  # Reserved for a WorkStation registration.
CONNECTION = "graph.connection"
CACHE = "graph.token_cache"
READ = ["User.Read", "Mail.Read", "Calendars.Read"]  # MSAL adds openid, profile and offline_access.
WRITE = {"email_drafts": "Mail.ReadWrite", "schedule_calendar_blocks": "Calendars.ReadWrite"}
LOGIN = "https://login.microsoftonline.com"
EXPIRED = "Outlook needs you to sign in again."
UNFINISHED = "Microsoft sign-in didn't finish. Your settings haven't changed."
_lock = threading.Lock()
_browser = threading.Lock()
_waiting = None  # listens for the browser's answer while a sign-in is open

# MSAL's loopback listener can log an entire authorisation URL, including the login hint.
logging.getLogger("msal.oauth2cli.authcode").setLevel(logging.CRITICAL)


class SignInRequired(McpError):
    pass


def view(s) -> dict:
    info = get_state(s, CONNECTION) or {}
    return {"connected": bool(info.get("id")), "active": bool(info.get("active")), "published": bool(PUBLISHED_CLIENT_ID),
            "client_id": info.get("client_id") or PUBLISHED_CLIENT_ID or settings.graph_client_id,
            "tenant": info.get("tenant", ""), "account": info.get("account", "")}


def _application(info, cache):
    return msal.PublicClientApplication(info["client_id"], authority=f"{LOGIN}/{info['tenant'] or 'common'}",
                                        token_cache=cache, timeout=20)


def _approval(info, scopes):
    tenant = info["tenant"] or "organizations"  # /adminconsent doesn't accept common
    query = urlencode({"client_id": info["client_id"], "redirect_uri": "http://localhost",
                       "scope": " ".join(f"https://graph.microsoft.com/{p}" for p in scopes)})
    return f"{LOGIN}/{tenant}/v2.0/adminconsent?{query}"


def _problem(result, info, scopes):
    # Never return Microsoft's description. It can include account and request details.
    codes = {str(c) for c in result.get("error_codes") or []}
    codes.update(re.findall(r"AADSTS(\d+)", result.get("error_description", "")))
    if codes & {"90093", "90094", "90095", "65001"} or result.get("error") == "consent_required":
        return {"approval": _approval(info, scopes)}
    if codes & {"53000", "53001", "53002", "53003", "53004", "53009"}:
        return {"error": "Your organisation’s sign-in rules blocked access. Check with your administrator."}
    if codes & {"700016", "50011", "50194", "7000218"}:
        return {"error": "Check the application ID, tenant and desktop redirect address in the registration guide."}
    # Someone who can't approve the app themselves can only go back or close the tab, so offer the link here too.
    return {"error": UNFINISHED, "approval": _approval(info, scopes)}


def _same_person(me_id, oid):
    """Graph calls a personal account by the last 16 digits of the object ID in its sign-in."""
    a, b = me_id.lower(), oid.lower()
    return a == b or (b.startswith("00000000-0000-0000-") and b.replace("-", "").lstrip("0") == a.lstrip("0"))


def cancel():
    """Stop waiting for the browser, so someone who closed the tab can start again at once."""
    if _waiting:
        _waiting.close()
    if _browser.acquire(timeout=10):
        _browser.release()


def locked_connection(s):
    row = s.get(SyncState, CONNECTION, with_for_update=True)
    return row.value if row and row.value else {}


def signin(client_id="", tenant="", enable=None):
    """Commit only a successful browser result. A declined upgrade leaves the read cache untouched."""
    from . import appconfig

    global _waiting
    if not _browser.acquire(blocking=False):
        return {"error": "Finish the Microsoft sign-in already open in your browser.", "busy": True}
    try:
        with SessionLocal() as s:
            before = get_state(s, CONNECTION) or {}
        if enable and not before.get("active"):
            return {"error": "Connect Outlook first."}
        if before.get("id"):
            info = dict(before)
        else:
            client_id = (PUBLISHED_CLIENT_ID or client_id or settings.graph_client_id).strip()
            tenant = tenant.strip().lower()
            if not re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", client_id):
                return {"error": "Enter the Application (client) ID from your Microsoft app registration."}
            if tenant and not re.fullmatch(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*", tenant):
                return {"error": "Enter a tenant ID or domain, or leave it blank."}
            info = {"client_id": client_id, "tenant": "" if tenant == "common" else tenant}

        scopes = READ + [scope for field, scope in WRITE.items() if field == enable or info.get(field)]
        cache = msal.SerializableTokenCache()
        app = _application(info, cache)
        with AuthCodeReceiver(port=0) as _waiting:
            try:
                result = app.acquire_token_interactive(scopes, prompt="select_account", timeout=300,
                                                       port=_waiting.get_port(), auth_code_receiver=_waiting)
            except msal.oauth2cli.oauth2.BrowserInteractionTimeoutError:  # nobody finished it, or it was cancelled
                result = {}
        if not result.get("access_token"):
            return _problem(result, info, scopes)
        granted = {p.rsplit("/", 1)[-1].lower() for p in result.get("scope", "").split()}
        if not all(p.lower() in granted for p in scopes):
            return {"error": "Microsoft didn't grant the requested permissions. Your settings haven't changed."}
        account, = app.get_accounts()
        # The same mailbox must own both the existing items and any new writes.
        owner = account["home_account_id"]
        if before.get("owner") and before["owner"] != owner:
            return {"error": "Choose the same Microsoft account you used to connect Outlook."}

        with _lock, SessionLocal() as s:
            if locked_connection(s) != before:
                return {"error": "Your connection changed during sign-in. Please try again."}
            me = get_state(s, "me") or {}
            # Work accounts identify /me by the object ID in the directory where sign-in took place.
            oid = (result.get("id_token_claims") or {}).get("oid")
            if not before.get("id") and oid and me.get("id") and not _same_person(me["id"], oid):
                return {"error": "Choose the Microsoft account that owns the mailbox already in WorkStation."}
            if enable:
                info[enable] = True
                if enable == "schedule_calendar_blocks":
                    set_state(s, "schedule.block_unsupported", None)
            info.update(id=uuid.uuid4().hex, active=True, owner=owner, since=datetime.now(timezone.utc).isoformat(),
                        account=account.get("username", ""))  # shown in setup and Settings
            set_state(s, CONNECTION, info)
            set_state(s, CACHE, secret.protect(cache.serialize()))
            if not before.get("active"):
                _refresh_profile(s)
            s.commit()
            appconfig.load(s)
        return {"connected": True}
    except Exception:
        return {"error": "Couldn't complete Microsoft sign-in. Check the registration and your connection, then try again."}
    finally:
        _waiting = None
        _browser.release()


def _refresh_profile(s):
    me = get_state(s, "me")
    if me:
        set_state(s, "me", {**me, "fetched": None})


def select(s, direct):
    """Switch without clearing either connection, its write preferences or collected items."""
    info = locked_connection(s)
    if direct and not info.get("id"):
        raise ValueError("Sign in with Microsoft first.")
    if not direct and not settings.proxy_url:
        raise ValueError("Set up the Logic App first.")
    if bool(info.get("active")) != direct or _browser.locked():
        set_state(s, CONNECTION, {**info, "active": direct, "since": datetime.now(timezone.utc).isoformat()})
        _refresh_profile(s)
        s.flush()


def disconnect(s):
    """Drop all Graph credentials. An existing Logic App keeps its own settings and sign-in."""
    info = locked_connection(s)
    if info.get("id"):
        set_state(s, CACHE, None)
        set_state(s, CONNECTION, {"client_id": info["client_id"], "tenant": info["tenant"],
                                  "since": datetime.now(timezone.utc).isoformat()})
        if info.get("active") and settings.proxy_url:
            _refresh_profile(s)
        s.flush()


class Tokens:
    """Bind a client to one sign-in. Recheck it on every page, including after Retry-After."""

    def __init__(self):
        self.connection = settings._graph_id
        self.app = None
        self.cache = msal.SerializableTokenCache()

    def access(self, write=None, refresh=False):
        # Serialise refresh with disconnect, including between the worker and API processes.
        with _lock, SessionLocal() as s:
            info = locked_connection(s)
            if not self.connection or not info.get("active") or info.get("id") != self.connection:
                raise McpError("Outlook connection changed. Try again.")
            if write and not info.get(write):
                raise McpError("Turn this on in Settings and allow Microsoft access first.")
            try:
                self.cache.deserialize(secret.unprotect(get_state(s, CACHE) or ""))
                self.app = self.app or _application(info, self.cache)
                account, = self.app.get_accounts()
                if account["home_account_id"] != info["owner"]:
                    raise ValueError
                scopes = [WRITE[write]] if write else READ
                result = self.app.acquire_token_silent_with_error(scopes, account, force_refresh=refresh) or {}
                if self.cache.has_state_changed:
                    set_state(s, CACHE, secret.protect(self.cache.serialize()))
                    s.commit()
            except (ValueError, KeyError):
                raise SignInRequired(EXPIRED) from None
            except Exception:
                raise McpError("Microsoft sign-in is unavailable. Try again later.") from None
            if result.get("error") in ("temporarily_unavailable", "server_error"):
                raise McpError("Microsoft sign-in is unavailable. Try again later.")
            if not result.get("access_token"):
                raise SignInRequired(EXPIRED)
            return result["access_token"]
