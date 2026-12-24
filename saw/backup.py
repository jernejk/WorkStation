"""Encrypted, portable snapshots. The sync client only ever sees ciphertext and opaque names.

One random directory per installation. 'key' wraps the random data key under the recovery
passphrase. Only the data key is saved locally (DPAPI on Windows). Each .index commits one
snapshot and names immutable .blob files. All paths below the chosen folder are ours.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from itertools import batched
from pathlib import Path
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy import JSON, Date, DateTime, LargeBinary, bindparam, func, select, text

from . import APP_VERSION, appconfig, llmconfig, org, secret, updates
from .config import settings
from .db import Base, SessionLocal, engine
from .state import get_state, set_state

log = logging.getLogger(__name__)
KEY = "backup.local"
ROOT = "WorkStation backups"
ID = r"[0-9a-f]{32}"
BLOB = r"[0-9a-f]{64}\.blob"
INDEX = ID + r"\.index"
MIB = 1024 * 1024
LIMIT = 4 * MIB
DAMAGED = "The backup is damaged or incomplete. Wait for sync to finish or try another backup."
UNAVAILABLE = ("Couldn't read the backup. Check the drive and connection, resume sync and make the "
               "WorkStation backups folder available offline, then try again.")
WRONG = "That recovery passphrase doesn't match. Check the folder and try again."
CACHES = {"person_photo", "org_icon"}
# Opt in to portable state. New sign-ins, installation ids, jobs, cursors and caches stay here.
PORTABLE = {
    appconfig.KEY, llmconfig.KEY, org.KEY, "me.manager", "manager.migrated", "followups_since",
    "me", "exclusions.personal_addresses", "engage.interests", "topics.rejected", "files.rejected",
    "azure.usage.settings", "copilot.usage.history", "cowork.usage.history", "cowork.me.totals",
    "cowork.me.daily", "llm.usage", "seed.examples_removed",
}
PRIVATE = {*appconfig.SECRETS, "api_key", "credential", "access_token", "refresh_token", "token",
           "password", "client_secret", "protected"}


class BackupError(Exception):
    """Only safe, actionable messages go back to the portal or into the status row."""


def _private(value):
    return isinstance(value, str) and value.startswith((secret.DPAPI, secret.PLAIN))


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()
                if k.lower() not in PRIVATE and not _private(k) and not _private(v)}
    if isinstance(value, list):
        return [_clean(v) for v in value if not _private(v)]
    if _private(value):
        return ""
    return value


def _portable(key, value):
    if key == appconfig.KEY:
        return {k: v for k, v in (value or {}).items() if k in appconfig.FIELDS and k != "browser_profiles"}
    if key == llmconfig.KEY:
        saved = {k: v for k, v in (value or {}).items() if k in llmconfig.FIELDS}
        sub = (value or {}).get("subscription")
        if sub:
            saved["subscription"] = {k: sub[k] for k in ("provider", "model")}
        return saved
    if key == "me" and value:
        return {**value, "fetched": None}  # whose work this is: the next connection has to be the same account
    if key == "azure.usage.settings":
        return {"credit": value.get("credit")} if value else {}
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _utc(value):
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _lines(conn, table):
    # SQLAlchemy returns None for both SQL NULL and JSON null. Wrap non-SQL-null JSON
    # in a one-element array, so even strings, scalars and JSON null round-trip.
    columns = list(table.c)
    checks = [c.is_(None) for c in columns if isinstance(c.type, JSON)]
    query = select(table, *checks).order_by(*table.primary_key)
    if table.name == "sync_state":
        query = query.where(table.c.key.in_(PORTABLE))
    pk = [columns.index(c) for c in table.primary_key]
    with conn.execution_options(yield_per=200).execute(query) as result:
        for row in result:
            nulls = iter(row[len(columns):])
            values = []
            for col, value in zip(columns, row):
                if isinstance(col.type, JSON):
                    if table.name == "sync_state":  # the only table that holds sign-ins and keys
                        value = _clean(_portable(row.key, value))
                    value = None if next(nulls) else [value]
                elif isinstance(value, datetime):
                    value = _utc(value).isoformat()
                elif isinstance(value, date):
                    value = value.isoformat()
                elif isinstance(value, bytes):
                    value = base64.b64encode(value).decode()
                values.append(value)
            yield _json(values) + b"\n", [values[i] for i in pk]


def _chunks(conn, table):
    # Anchor to stable primary keys so inserting a message doesn't shift every later chunk.
    buf = bytearray()
    for line, pk in _lines(conn, table):
        buf.extend(line)
        while len(buf) >= LIMIT:
            yield bytes(buf[:LIMIT])
            del buf[:LIMIT]
        if len(buf) >= MIB and hashlib.sha256(_json(pk)).digest()[0] == 0:
            yield bytes(buf)
            buf.clear()
    if buf:
        yield bytes(buf)


def _seal(key, name, data):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, data, name.encode())


def _open(key, name, data):
    try:
        return AESGCM(key).decrypt(data[:12], data[12:], name.encode())
    except (InvalidTag, ValueError):
        raise BackupError(DAMAGED) from None


def _atomic(path, data):
    tmp = path.with_name(secrets.token_hex(16) + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path, limit):
    if path.is_symlink() or path.is_junction():
        raise BackupError(DAMAGED)
    try:
        with path.open("rb") as f:
            data = f.read(limit + 1)
    except FileNotFoundError:
        raise BackupError(DAMAGED) from None
    except OSError:
        raise BackupError(UNAVAILABLE) from None
    if len(data) > limit:
        raise BackupError(DAMAGED)
    return data


def _derive(phrase, salt):
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(phrase.encode())


def _wrap(folder, key, phrase):
    salt = secrets.token_bytes(16)
    data = salt + _seal(_derive(phrase, salt), "key/" + folder.name, key)
    # An accidental bit flip in the wrapper should not be reported as a mistyped passphrase.
    _atomic(folder / "key", data + hashlib.sha256(data).digest())


def _wrapper(folder):
    raw = _read(folder / "key", 108)
    if len(raw) != 108 or hashlib.sha256(raw[:-32]).digest() != raw[-32:]:
        raise BackupError(DAMAGED)
    return raw[:-32]


def _unlock(folder, phrase):
    data = _wrapper(folder)
    try:
        return AESGCM(_derive(phrase, data[:16])).decrypt(data[16:28], data[28:], ("key/" + folder.name).encode())
    except InvalidTag:
        raise BackupError(WRONG) from None


def _index(folder, key, name):
    if not re.fullmatch(INDEX, name):
        raise BackupError(DAMAGED)
    data = _read(folder / name, 32 * MIB)
    m = json.loads(_open(key, name, data))
    if m["format"] != 1 or not updates.version_key(m["version"]):
        raise BackupError("This backup needs a newer WorkStation. Update first.")
    return m


def _indices(folder):
    return [p.name for p in folder.iterdir() if re.fullmatch(INDEX, p.name)]


def _prune(folder, key, now):
    """Read every manifest before deleting any. Never follow a filename supplied by a manifest."""
    entries = [(_index(folder, key, name), name) for name in _indices(folder)]
    days, months, keep = set(), set(), set()
    latest = now.year * 12 + now.month
    for m, name in sorted(entries, key=lambda pair: pair[0]["at"], reverse=True):
        day = date.fromisoformat(m["day"])
        month = day.year * 12 + day.month
        # Today's are all kept: "Back up now" before a restore mustn't remove the one being restored.
        if day >= now.date() or (day not in days and len(days) < 30) or (month not in months and month > latest - 12):
            days.add(day)
            months.add(month)
            keep.update(blob for t in m["tables"].values() for blob, size in t["blocks"])
        else:
            (folder / name).unlink()
    for p in folder.iterdir():
        if re.fullmatch(BLOB, p.name) and p.name not in keep:
            p.unlink()


def _reconnect(conn):
    """Record only what to ask for after a move, never the connection details."""
    state = Base.metadata.tables["sync_state"]
    rows = dict(conn.execute(select(state.c.key, state.c.value).where(state.c.key.in_(
        (appconfig.KEY, llmconfig.KEY)))).all())
    app = rows.get(appconfig.KEY) or {}
    model = rows.get(llmconfig.KEY) or {}
    provider = (model.get("subscription") or {}).get("provider")
    steps = [("microsoft365", "Connect Microsoft 365 again, with the same account.")]
    if provider == "copilot":
        steps.append(("model", "Add your GitHub Copilot token for the AI model."))
    elif provider == "chatgpt":
        steps.append(("model", "Sign in to ChatGPT again."))
    elif provider:
        steps.append(("model", "Check your AI model and sign in to it again."))
    elif model.get("api_key") or settings.llm_api_key:
        steps.append(("model", "Add the API key for your Azure AI model."))
    if app.get("browser_profiles", settings.browser_profiles):
        steps.append(("browser", "Choose your work Edge profiles again."))
    if app.get("github_token", settings.github_token):
        steps.append(("github", "Add your GitHub token for Copilot credits."))
    steps.append(("backup", "Turn on daily backup on this PC."))
    return [{"step": step, "text": text} for step, text in steps]


def _snapshot(folder, key, now, machine):
    manifest = {"format": 1, "version": APP_VERSION, "machine": machine, "size": 0,
                "at": _utc(now).isoformat(), "day": now.date().isoformat(), "tables": {}}
    names_key = hmac.digest(key, b"WorkStation blob names", "sha256")
    with engine.connect() as conn:
        if conn.dialect.name == "postgresql":
            conn.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
        else:
            conn.exec_driver_sql("BEGIN")  # sqlite3 doesn't start a transaction for SELECT
        manifest["reconnect"] = _reconnect(conn)
        for t in Base.metadata.sorted_tables:
            if t.name in CACHES:
                continue
            blocks = []
            manifest["tables"][t.name] = {"columns": list(t.c.keys()), "blocks": blocks}
            for data in _chunks(conn, t):
                name = hmac.digest(names_key, t.name.encode() + b"/" + data, "sha256").hex() + ".blob"
                path = folder / name
                aad = t.name + "/" + name
                try:
                    good = path.exists() and _open(key, aad, _read(path, LIMIT + 28)) == data
                except BackupError as e:
                    if str(e) != DAMAGED:
                        raise
                    good = False
                if not good:  # new, or damaged since: a new snapshot must never point at a bad file
                    _atomic(path, _seal(key, aad, data))
                blocks.append([name, len(data) + 28])
                manifest["size"] += len(data) + 28
    name = secrets.token_hex(16) + ".index"
    _atomic(folder / name, _seal(key, name, _json(manifest)))
    try:
        _prune(folder, key, now)
    except BackupError:
        # An older index can't be read, so there's no telling which files it used. Remove nothing; today's backup is good.
        log.warning("backup: an older backup can't be read, so nothing old was removed")
    return manifest


def _decode(col, value):
    if value is None:
        if not col.nullable:
            raise BackupError(DAMAGED)
        return None
    if isinstance(col.type, JSON):
        inner, = value
        return JSON.NULL if inner is None else inner
    if isinstance(col.type, DateTime):
        return _utc(datetime.fromisoformat(value))
    if isinstance(col.type, Date):
        return date.fromisoformat(value)
    if isinstance(col.type, LargeBinary):
        return base64.b64decode(value, validate=True)
    return value


def _row(table, columns, line):
    row = {col.name: _decode(col, v) for col, v in zip(columns, json.loads(line), strict=True)}
    if table.name == "sync_state":
        if row["key"] not in PORTABLE:
            raise BackupError(DAMAGED)
        row["value"] = _clean(_portable(row["key"], row["value"]))
        if row["key"] == llmconfig.KEY:
            # Remember the model, but leave it disconnected. A key in this PC's .env belongs to another endpoint.
            if "base_url" in row["value"]:
                row["value"]["api_key"] = ""
            if row["value"].get("subscription"):
                row["value"]["subscription"]["credential"] = ""
    return row


def _rows(stage, key, table, spec):
    stage.seek(spec["offset"])
    columns = [table.c[c] for c in spec["columns"]]
    tail = bytearray()
    for name, size in spec["blocks"]:
        data = _open(key, table.name + "/" + name, stage.read(size))
        lines = data.split(b"\n")
        for line in lines[:-1]:
            tail.extend(line)
            yield _row(table, columns, tail)
            tail.clear()
        tail.extend(lines[-1])
    if tail:
        raise BackupError(DAMAGED)


def _stage(stage, folder, key, m):
    """Hydrate once, outside the database transaction. Stage ciphertext only, even on a crash."""
    if updates.is_newer(m["version"], APP_VERSION):
        raise BackupError("This backup is from a newer WorkStation. Update first.")
    for name, spec in m["tables"].items():
        table = Base.metadata.tables[name]
        if name in CACHES or not set(table.primary_key.columns.keys()) <= set(spec["columns"]):
            raise BackupError(DAMAGED)
        spec["offset"] = stage.tell()
        for blob, size in spec["blocks"]:
            if not re.fullmatch(BLOB, blob) or not 28 < size <= LIMIT + 28:
                raise BackupError(DAMAGED)
            data = _read(folder / blob, size)
            if len(data) != size:
                raise BackupError(DAMAGED)
            stage.write(data)
        for _ in _rows(stage, key, table, spec):
            pass  # authenticate every block and decode every row before replacing anything


def _insert(conn, stage, key, table, spec):
    # Missing columns in older backups are omitted so SQLAlchemy/server defaults apply.
    binds = {c.name: bindparam(c.name, type_=JSON(none_as_null=True)) for c in table.c
             if c.name in spec["columns"] and isinstance(c.type, JSON)}
    stmt = table.insert().values(**binds) if binds else table.insert()
    # A merge can point at a later follow-up. Insert self-references in a second pass.
    refs = [fk.parent.name for fk in table.foreign_keys if fk.column.table is table]
    for batch in batched(_rows(stage, key, table, spec), 200):
        for row in batch:
            for field in refs:
                row[field] = None
        conn.execute(stmt, list(batch))
    for field in refs:
        update = table.update().where(table.c.id == bindparam("_id")).values({field: bindparam("_ref")})
        changes = ({"_id": row["id"], "_ref": row[field]} for row in _rows(stage, key, table, spec)
                   if row.get(field) is not None)
        for batch in batched(changes, 200):
            conn.execute(update, list(batch))


def _replace(stage, key, m):
    tables = Base.metadata.sorted_tables
    with engine.begin() as conn:
        for table in reversed(tables):
            stmt = table.delete()
            if table.name == "sync_state":
                # Keep this installation's identity and update history. Never adopt the source's
                # backup destination or start uploading restored mail without asking.
                stmt = stmt.where(table.c.key.not_in(("telemetry.installation", "whats_new", "updates")))
            conn.execute(stmt)
        for table in tables:
            if spec := m["tables"].get(table.name):
                _insert(conn, stage, key, table, spec)
        if conn.dialect.name == "postgresql":
            for t in tables:
                col = t.autoincrement_column
                if col is not None:
                    # The server returns a qualified, quoted sequence name. Unlike setval,
                    # RESTART rolls back with the replacement transaction.
                    seq = conn.scalar(select(func.pg_get_serial_sequence(t.name, col.name)))
                    if seq:
                        last = conn.scalar(select(func.max(col))) or 0
                        conn.exec_driver_sql(f"ALTER SEQUENCE {seq} RESTART WITH {max(1, last + 1)}")


def _folder(path):
    folder = Path(path)
    if not folder.is_absolute() or not folder.is_dir():
        raise BackupError("Choose an existing folder. Check the full path and that the drive is connected.")
    return folder


def _child(parent, name):
    p = parent / name
    if p.is_symlink() or p.is_junction():
        raise BackupError("Choose the original backup folder, not a link.")
    return p


def _archive(path, ident):
    if not re.fullmatch(ID, ident):
        raise BackupError(DAMAGED)
    return _child(_child(_folder(path), ROOT), ident)


def discover(path, phrase):
    root = _child(_folder(path), ROOT)
    if not root.is_dir():
        raise BackupError("No WorkStation backups found. Choose the folder containing WorkStation backups.")
    found, warnings = [], set()
    for p in root.iterdir():
        if not re.fullmatch(ID, p.name):
            continue
        try:
            folder = _archive(path, p.name)
            key = _unlock(folder, phrase)
            for name in _indices(folder):
                try:
                    m = _index(folder, key, name)
                    found.append({"id": p.name, "index": name, "machine": m["machine"], "at": m["at"],
                                  "size": m["size"], "version": m["version"]})
                except BackupError as e:
                    warnings.add(str(e))
        except BackupError as e:
            warnings.add(str(e))
    if not found:
        raise BackupError(" ".join(sorted(warnings)) or "No completed backups found here.")
    return {"copies": sorted(found, key=lambda x: x["at"], reverse=True),
            "warnings": sorted(warnings - {WRONG})}


# Updated only by the operation holding exclusive(). Polling never waits on that lock.
_progress = None


@contextmanager
def _phase(label):
    global _progress
    _progress = label
    try:
        yield
    finally:
        _progress = None


def restore(path, phrase, ident, index):
    with tempfile.TemporaryFile() as stage:
        with _phase("checking"):
            folder = _archive(path, ident)
            key = _unlock(folder, phrase)
            m = _index(folder, key, index)
            _stage(stage, folder, key, m)
        with _phase("restoring"):
            _replace(stage, key, m)
    return m["reconnect"]


def _windows_folders():
    import winreg

    accounts = r"Software\Microsoft\OneDrive\Accounts"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, accounts) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as account:
                        path = Path(winreg.QueryValueEx(account, "UserFolder")[0])
                        try:
                            label = "OneDrive - " + winreg.QueryValueEx(account, "DisplayName")[0]
                        except OSError:
                            label = path.name
                        yield label, path
                except OSError:
                    continue
    except OSError:
        pass
    for name in ("OneDriveCommercial", "OneDriveConsumer", "OneDrive"):
        if path := os.environ.get(name):
            yield Path(path).name, Path(path)
    for drive in os.listdrives():
        yield f"Google Drive ({drive[:2]})", Path(drive) / "My Drive"
    for name in ("Google Drive", "My Drive"):
        yield "Google Drive", Path.home() / name


def suggestions():
    seen, choices = set(), []
    if os.name == "nt":
        candidates = _windows_folders()
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "CloudStorage"
        candidates = [(p.name, p) for p in root.glob("OneDrive-*")]
        candidates += [(p.name, p / "My Drive") for p in root.glob("GoogleDrive-*")]
    else:
        return []
    for label, p in candidates:
        if p not in seen and p.is_dir():
            seen.add(p)
            choices.append({"label": label, "path": str(p)})
    return choices


def _sync_warning(folder):
    """Windows Cloud Files providers can report disconnection. Other folders have no upload receipt."""
    if os.name == "nt":
        import ctypes

        try:
            info = ctypes.create_string_buffer(2048)
            query = ctypes.WinDLL("cldapi").CfGetSyncRootInfoByPath
            if query(str(folder), 2, info, len(info), None) == 0:  # CF_SYNC_ROOT_INFO_PROVIDER
                status = ctypes.c_uint32.from_buffer(info).value
                if not status or status & 0xC0000040:
                    return "Saved locally, but sync appears paused or offline. Resume sync and check the upload."
        except (AttributeError, OSError):
            pass
    return None


def check(path):
    folder = _folder(path)
    return {"has_backups": _child(folder, ROOT).is_dir(), "writable": os.access(folder, os.W_OK)}


def _now():
    return datetime.now(ZoneInfo(settings.timezone))


def status(s):
    cfg = get_state(s, KEY)
    if not cfg:
        return {"enabled": False, "progress": progress()}
    since = datetime.fromisoformat(cfg.get("success") or cfg["start"])
    return {"enabled": True, "progress": progress(), "path": cfg["path"], "last": cfg.get("success"), "size": cfg.get("size"), "error": cfg.get("error"),
            "overdue": _now() - since >= timedelta(days=3)}


def _save(cfg):
    with SessionLocal.begin() as s:
        set_state(s, KEY, cfg)


def _config():
    with SessionLocal() as s:
        cfg = get_state(s, KEY)
    if not cfg:
        raise BackupError("Set up daily backups first.")
    return cfg


def _data_key(cfg):
    try:
        return bytes.fromhex(secret.unprotect(cfg["key"]))
    except ValueError:
        raise BackupError("This account can't unlock the daily backup. Set up a new backup.") from None


def configure(path, phrase):
    root = _child(_folder(path), ROOT)
    root.mkdir(exist_ok=True)
    folder = root / secrets.token_hex(16)
    folder.mkdir()
    key = AESGCM.generate_key(bit_length=256)
    _wrap(folder, key, phrase)
    _save({"path": path, "id": folder.name, "key": secret.protect(key.hex()), "start": _now().isoformat()})


def change_phrase(current, phrase):
    cfg = _config()
    folder = _archive(cfg["path"], cfg["id"])
    key = _unlock(folder, current)
    if key != _data_key(cfg):
        raise BackupError(DAMAGED)
    _wrap(folder, key, phrase)


def disable():
    _save(None)


def _machine():
    return socket.gethostname()


def run(*, daily=False):
    with SessionLocal() as s:
        cfg = get_state(s, KEY)
    if not cfg:
        if daily:
            return
        raise BackupError("Set up daily backups first.")
    now = _now()
    if daily and cfg.get("attempt"):
        last = datetime.fromisoformat(cfg["attempt"])
        if last.astimezone(now.tzinfo).date() == now.date() and (not cfg.get("error") or now - last < timedelta(hours=3)):
            return
    try:
        with _phase("backing_up"):
            folder = _archive(cfg["path"], cfg["id"])
            _wrapper(folder)
            size = _snapshot(folder, _data_key(cfg), now, _machine())["size"]
            error = _sync_warning(folder)
    except BackupError as e:
        error = str(e)
    except OSError:
        error = "Couldn't write the backup. Check free space, permissions and whether the drive is connected."
    except Exception:
        error = "Couldn't finish the backup. Try again from Settings."
    if not error:
        cfg.update(success=now.isoformat(), size=size)
    _save({**cfg, "attempt": now.isoformat(), "error": error})


_lock = threading.Lock()
WAIT = 300  # seconds a backup or restore someone asked for waits for a collection to finish
_waiting = set()


def progress():
    return _progress or ("waiting" if _waiting else None)


def wanted():
    """Someone is waiting: the worker lets them go first, or fetching a long history would keep them out for hours."""
    return bool(_waiting)


@contextmanager
def exclusive(wait=False):
    """One worker operation, backup or restore, without locking user data. Fails fast unless told to wait.

    The desktop threads share the lock. Postgres also covers a separately hosted worker.
    """
    busy = "A collection, backup or restore is running. Try again when it finishes."
    me = object()
    if wait:
        _waiting.add(me)
    try:
        got = _lock.acquire(timeout=WAIT if wait else 0)
    finally:
        _waiting.discard(me)
    if not got:
        raise BackupError(busy)
    try:
        if engine.dialect.name == "postgresql":
            with engine.begin() as conn:
                if not conn.scalar(text("SELECT pg_try_advisory_xact_lock(89312025)")):
                    raise BackupError(busy)
                yield
        elif engine.url.database and engine.url.database != ":memory:":
            # Separate SQLite worker processes take a lock on a companion file, never
            # on the live database. Closing the connection (including on a crash) releases it.
            mutex = sqlite3.connect(engine.url.database + ".worker.db", timeout=0)
            try:
                try:
                    mutex.execute("BEGIN EXCLUSIVE")
                except sqlite3.OperationalError:
                    raise BackupError(busy) from None
                yield
            finally:
                mutex.close()
        else:
            yield
    finally:
        _lock.release()
