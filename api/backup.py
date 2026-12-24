"""Backup and restore are local portal operations. Never accept a cross-site folder probe."""

import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr, StrictBool
from sqlalchemy.exc import SQLAlchemyError

from saw import appconfig, backup, chatgpt_auth, llmconfig, org, setup_azure, setup_model
from saw.db import SessionLocal

from .ask import paused


def local(request: Request, response: Response):
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", host)
            or (origin is not None and origin != f"{request.url.scheme}://{host}")
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or request.headers.get("content-type", "").split(";")[0] != "application/json"):
        raise HTTPException(403, "Open Backup and restore in WorkStation.")
    response.headers["Cache-Control"] = "no-store"
    try:
        yield
    except backup.BackupError as e:
        raise HTTPException(400, str(e)) from None
    except OSError:
        raise HTTPException(400, backup.UNAVAILABLE + " Check free space and write permissions too.") from None
    except (SQLAlchemyError, ValueError, KeyError, TypeError):
        # SQL errors can include data and paths. Never return them to the browser.
        raise HTTPException(400, "Couldn't complete the operation. Check the backup and available space.") from None


router = APIRouter(prefix="/api/backup", dependencies=[Depends(local)])


class Folder(BaseModel):
    path: str


class Unlock(Folder):
    phrase: SecretStr


class NewPhrase(BaseModel):
    phrase: SecretStr
    repeat: SecretStr

    def checked(self):
        if self.phrase != self.repeat:
            raise backup.BackupError("The passphrases don't match.")
        value = self.phrase.get_secret_value()
        if len(value.strip()) < 12:
            raise backup.BackupError("Use at least 12 characters for the recovery passphrase.")
        return value


class Configure(Folder, NewPhrase):
    pass


class Change(NewPhrase):
    current: SecretStr


class Restore(Unlock):
    id: str
    index: str
    replace: StrictBool


@router.get("")
def status():
    with SessionLocal() as s:
        return backup.status(s)


@router.get("/folders")
def suggestions():
    return backup.suggestions()


@router.post("/check")
def check(body: Folder):
    return backup.check(body.path)


@router.post("/configure")
def configure(body: Configure):
    phrase = body.checked()
    with backup.exclusive(wait=True):
        backup.configure(body.path, phrase)
        backup.run()
    return status()


@router.post("/now")
def now():
    with backup.exclusive(wait=True):
        backup.run()
    return status()


@router.post("/disable")
def disable():
    with backup.exclusive(wait=True):
        backup.disable()
    return status()


@router.post("/phrase")
def change(body: Change):
    phrase = body.checked()
    with backup.exclusive(wait=True):
        backup.change_phrase(body.current.get_secret_value(), phrase)
    return status()


@router.post("/list")
def copies(body: Unlock):
    return backup.discover(body.path, body.phrase.get_secret_value())


@router.post("/restore")
def restore(body: Restore):
    if not body.replace:
        raise backup.BackupError("Confirm that you want to replace the data and settings on this PC.")
    with backup.exclusive(wait=True):
        if setup_azure.busy() or chatgpt_auth.status()["pending"] or setup_model.job["status"] == "running":
            raise backup.BackupError("Finish signing in or setting up your model before restoring.")
        with paused():
            reconnect = backup.restore(body.path, body.phrase.get_secret_value(), body.id, body.index)
        setup_azure.clear_local_signin()
        setup_model.job.update(status="idle", step=None, error=None, result=None)
        with SessionLocal() as s:
            appconfig.load(s)
            llmconfig.load(s)
            org.load(s)
    return {"restored": True, "reconnect": reconnect}
