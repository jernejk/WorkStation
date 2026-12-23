"""Sign in with ChatGPT for a local open-source app. Only the system browser sees the authorisation page.

https://developers.openai.com/siwc/token-sharing-open-source/sign-in
"""

import base64
import hashlib
import json
import secrets
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt

from . import llmconfig, secret
from .config import Subscription
from .db import SessionLocal
from .models import SyncState
from .state import set_state

ISSUER = "https://auth.openai.com"
AUTH = ISSUER + "/api/accounts"
RESOURCE = "https://api.openai.com/v1"
REGISTER = "dynamic_agent_client"
PLAN = "chatgpt.tokens.use.direct"
KEY = "chatgpt.account"
_lock = threading.Lock()
_pending: threading.Event | None = None
_error = ""


class SignInError(ValueError):
    """Safe to show. Never include the authorisation URL, a token or a provider response."""


def _read(s, *, lock=False) -> dict:
    row = s.get(SyncState, KEY, with_for_update=lock)
    if not row or not row.value:
        return {}
    try:
        return json.loads(secret.unprotect(row.value["protected"]))
    except (KeyError, ValueError):
        raise SignInError("This Windows account can't read the ChatGPT sign-in.") from None


def _store(s, profile: dict):
    set_state(s, KEY, {"protected": secret.protect(json.dumps(profile))})
    s.commit()


def status() -> dict:
    with SessionLocal() as s:
        profile = _read(s)
    return {"connected": bool(profile.get("access_token")), "registered": bool(profile.get("client_id")),
            "pending": _pending is not None, "error": _error, "email": profile.get("email")}


def candidate(s, model: str) -> Subscription:
    profile = _read(s)
    if not profile.get("access_token"):
        raise SignInError("Sign in with ChatGPT first.")
    _, model, _ = llmconfig.validate("", model, "")
    # A selection references one login. It can never start using a different account after sign-out.
    return Subscription("chatgpt", model, profile["connection"])


def _tokens(client_id: str, grant: dict, old: dict) -> dict:
    try:
        response = httpx.post(AUTH + "/oauth/token", data={**grant, "client_id": client_id, "resource": RESOURCE},
                              timeout=20)
        response.raise_for_status()
        data = response.json()
        scopes = data.get("scope", old.get("scope", ""))
        if PLAN not in scopes.split() or "resource.invoke" not in scopes.split():
            raise SignInError("Allow WorkStation to use your ChatGPT plan when you sign in.")
        refresh = data.get("refresh_token") or old.get("refresh_token")
        if not refresh or not data.get("access_token") or data.get("token_type", "").lower() != "bearer":
            raise SignInError("ChatGPT didn't grant ongoing access. Sign in again.")
        return {**old, "client_id": client_id, "access_token": data["access_token"], "refresh_token": refresh,
                "expires": time.time() + int(data["expires_in"]), "scope": scopes,
                "id_token": data.get("id_token", old.get("id_token"))}
    except SignInError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise SignInError("Couldn't renew or complete ChatGPT sign-in. Please sign in again.") from None


def _identity(encoded: str, client_id: str, nonce: str) -> dict:
    header = jwt.get_unverified_header(encoded)
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise SignInError("Unexpected ChatGPT identity. Try signing in again.")
    jwks = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=10)
    key = jwks.get_signing_key_from_jwt(encoded)
    identity = jwt.decode(encoded, key.key, algorithms=["RS256"], issuer=ISSUER, audience=client_id,
                          options={"require": ["exp", "iat", "sub", "iss", "aud", "nonce"]}, leeway=5)
    if not secrets.compare_digest(identity["nonce"], nonce) or not identity["sub"]:
        raise SignInError("Couldn't confirm the ChatGPT account. Please sign in again.")
    return identity


def _exchange(query, attempt):
    client = query.get("client_id", attempt["client_id"])
    if query.get("error") or not query.get("code"):
        raise SignInError("ChatGPT sign-in was cancelled or declined.")
    if not client or client == REGISTER or attempt["client_id"] not in (REGISTER, client):
        raise SignInError("ChatGPT returned an unexpected registration. Please sign in again.")
    profile = _tokens(client, {"grant_type": "authorization_code", "code": query["code"],
                               "code_verifier": attempt["verifier"], "redirect_uri": attempt["redirect_uri"]}, {})
    identity = _identity(profile["id_token"], client, attempt["nonce"])
    with SessionLocal() as s:
        old = _read(s, lock=True)
        if attempt["client_id"] != REGISTER and (client != old.get("client_id") or identity["sub"] != old.get("sub")):
            raise SignInError("Sign in with the ChatGPT account you connected before.")
        profile.update(host=old["host"], sub=identity["sub"], email=identity.get("email"),
                       connection=old.get("connection") or uuid.uuid4().hex)
        _store(s, profile)


def start(new: bool = False):
    global _pending, _error
    with _lock, SessionLocal() as s:
        if _pending:
            return status()
        profile = _read(s)
        if new and profile.get("access_token"):
            raise SignInError("Sign out before choosing another account.")
        if not profile.get("host"):
            profile["host"] = uuid.uuid4().urn
            _store(s, profile)
        client = REGISTER if new else profile.get("client_id", REGISTER)
        stop = threading.Event()
        attempt = {"state": secrets.token_urlsafe(), "nonce": secrets.token_urlsafe(),
                   "verifier": secrets.token_urlsafe(48), "client_id": client}

        class Callback(BaseHTTPRequestHandler):
            timeout = 5  # a stalled local connection must not hold the listener open

            def log_message(self, *args):
                pass  # the request line contains the one-time code

            def do_GET(self):
                global _error
                url = urlsplit(self.path)
                values = {k: v[0] for k, v in parse_qs(url.query).items() if len(v) == 1}
                if (url.path != "/auth/callback" or stop.is_set() or
                        not secrets.compare_digest(values.get("state", "").encode(), attempt["state"].encode())):
                    self.send_error(400)
                    return
                stop.set()
                try:
                    _exchange(values, attempt)
                except SignInError as exc:
                    _error = str(exc)
                except Exception:
                    _error = "Couldn't verify this sign-in. Please try again."
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                message = _error or "ChatGPT is connected."
                self.wfile.write((message + " Close this tab and return to WorkStation.").encode())

        server = HTTPServer(("127.0.0.1", 0), Callback)
        server.timeout = 0.5
        attempt["redirect_uri"] = f"http://127.0.0.1:{server.server_port}/auth/callback"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt["verifier"].encode()).digest()).rstrip(b"=").decode()
        params = {k: attempt[k] for k in ("client_id", "redirect_uri", "state", "nonce")}
        params.update(ext_agent_host_id=profile["host"], resource=RESOURCE, response_type="code",
                      scope=f"openid profile email offline_access resource.invoke {PLAN}",
                      code_challenge=challenge, code_challenge_method="S256")
        if client == REGISTER:
            params["agent_name_hint"] = "WorkStation"
        _pending, _error = stop, ""

        def listen():
            global _pending, _error
            try:
                with server:
                    if not webbrowser.open(AUTH + "/authorize?" + urlencode(params)):
                        _error = "Couldn't open the browser for ChatGPT sign-in."
                        return
                    deadline = time.monotonic() + 600
                    while not stop.is_set() and time.monotonic() < deadline:
                        server.handle_request()
                    if not stop.is_set():
                        _error = "ChatGPT sign-in timed out. Please try again."
            except Exception:
                _error = "Couldn't complete ChatGPT sign-in. Please try again."
            finally:
                with _lock:
                    _pending = None

        threading.Thread(target=listen, daemon=True, name="chatgpt-signin").start()
    return status()


def cancel():
    with _lock:
        if _pending:
            _pending.set()


def access(sub: Subscription, rejected: str = "") -> str:
    # The API and collector can run in different processes. Serialise rotation in Postgres as well.
    with _lock, SessionLocal() as s:
        p = _read(s, lock=True)
        if not sub.credential or sub.credential != p.get("connection"):
            raise SignInError("Sign in with ChatGPT and test your model in Settings → AI model.")
        if p["expires"] < time.time() + 90 or rejected == p["access_token"]:
            p = _tokens(p["client_id"], {"grant_type": "refresh_token", "refresh_token": p["refresh_token"]}, p)
            _store(s, p)
        return p["access_token"]


def disconnect():
    global _error
    with _lock, SessionLocal() as s:
        if _pending:
            raise SignInError("Cancel the current sign-in first.")
        p = _read(s, lock=True)
        revoked = not p.get("refresh_token")
        if not revoked:
            for delay in (0, 1):
                time.sleep(delay)
                try:
                    r = httpx.post(AUTH + "/oauth/revoke", timeout=8, data={"client_id": p["client_id"],
                                   "token_type_hint": "refresh_token", "token": p["refresh_token"]})
                    revoked = r.status_code == 200
                    if r.status_code < 500:
                        break
                except httpx.HTTPError:
                    pass
        sub = llmconfig.subscription(s)
        if sub and sub.provider == "chatgpt":
            llmconfig.choose(s, Subscription("chatgpt", "", ""))
        _store(s, {k: p[k] for k in ("host", "client_id", "sub") if k in p})
        _error = "" if revoked else "Signed out locally. Disconnect WorkStation in ChatGPT Settings to confirm revocation."
    return status()
