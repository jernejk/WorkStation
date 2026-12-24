"""Settings → AI model: the language model's endpoint, deployment, reasoning effort and API key."""

import json
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw import ask, chatgpt_auth, chatgpt_model, claude_api, claude_code, github_model, llm_call, llmconfig, secret
from saw.config import Subscription, settings
from saw.db import SessionLocal

router = APIRouter(prefix="/api/settings/model")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class ModelIn(BaseModel):
    provider: Literal["azure", "copilot", "chatgpt", "claude_code", "claude_api"] = "azure"
    copilot_token: str | None = None
    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""
    api_key: str | None = None  # blank: keep the current key


def candidate(body: ModelIn, s: Session) -> Subscription:
    if body.provider == "claude_code":
        return Subscription(body.provider, claude_code.validate_model(body.model.strip()), claude_code.CHOSEN)
    if body.provider == "chatgpt":
        return chatgpt_auth.candidate(s, body.model)
    if body.provider not in ("copilot", "claude_api"):
        raise ValueError("Choose a subscription provider.")
    token = ((body.copilot_token if body.provider == "copilot" else body.api_key) or "").strip()
    # A header can't hold these, and the HTTP library's complaint would quote the key.
    if body.provider == "claude_api" and not (token.isascii() and token.isprintable() and " " not in token):
        raise ValueError("That doesn't look like an API key. Copy it again from the Claude Console.")
    current = llmconfig.subscription(s)
    if token:
        credential = secret.protect(token)
    elif current and current.provider == body.provider and current.credential:
        credential = current.credential
    elif body.provider == "claude_api":
        raise ValueError("Enter an Anthropic API key.")
    else:
        raise ValueError("Enter a GitHub token with Copilot Requests permission.")
    _, model, _ = llmconfig.validate("", body.model, "")
    return Subscription(body.provider, model, credential)


@router.post("/models")
def available(body: ModelIn, s: Session = Depends(db)):
    try:
        if body.provider == "claude_code":
            raise ValueError("Choose a Claude Code model and test it to check availability.")
        sub = candidate(body, s)
        source = {"chatgpt": chatgpt_model, "copilot": github_model, "claude_api": claude_api}[sub.provider]
        return source.models(sub)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


def check(sub: Subscription):
    if not sub.model:
        raise ValueError("Choose a model first.")
    body = {"input": [{"role": "system", "content": "Reply with JSON only."},
                      {"role": "user", "content": 'Reply with {"ok":true}.'}],
            "text": {"format": {"type": "json_object"}}}
    if sub.provider in ("claude_code", "claude_api") and settings.llm_reasoning_effort:
        body["reasoning"] = {"effort": settings.llm_reasoning_effort}
    started = time.monotonic()
    response = llm_call.subscribed(sub, body, timeout=60)
    try:
        ok = json.loads(ask._text(response)) == {"ok": True}
    except ValueError:
        ok = False
    if not ok:
        raise ValueError("The model didn't return the expected JSON. Try another model.")
    seconds = round(time.monotonic() - started, 1)
    return {"ok": True, "message": f"{sub.model} answered in {seconds}s.", "seconds": seconds}


@router.get("/claude-code")
def claude_status():
    try:
        return claude_code.status()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/claude-code/signin")
def claude_sign_in(request: Request):
    # Another website can't send this content type without permission, so it can't open a sign-in window.
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(415, "Sign in from WorkStation.")
    try:
        claude_code.sign_in()
        return claude_code.status()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/claude-code/signin")
def claude_cancel_sign_in():
    claude_code.cancel_sign_in()
    return claude_status()


def _stop_using(s: Session, provider: str):
    sub = llmconfig.subscription(s)
    if sub and sub.provider == provider:
        # Keep Azure settings dormant. Only Test and save should send work to a provider again.
        llmconfig.choose(s, Subscription(sub.provider, "", ""))
        s.commit()
    return llmconfig.view(s)


@router.delete("/claude-code")
def disconnect_claude(s: Session = Depends(db)):
    return _stop_using(s, "claude_code")


@router.delete("/claude-api")
def remove_claude_key(s: Session = Depends(db)):
    return _stop_using(s, "claude_api")


@router.get("/chatgpt")
def chatgpt_status():
    try:
        return chatgpt_auth.status()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class AccountAction(BaseModel):
    action: Literal["signin", "new", "cancel", "signout"]


@router.post("/chatgpt")
def chatgpt_account(body: AccountAction):
    try:
        if body.action == "signout":
            return chatgpt_auth.disconnect()
        if body.action == "cancel":
            chatgpt_auth.cancel()
            return chatgpt_auth.status()
        return chatgpt_auth.start(new=body.action == "new")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except OSError:
        raise HTTPException(400, "Couldn't open a local port for ChatGPT sign-in.") from None


@router.get("")
def model_get(s: Session = Depends(db)):
    return llmconfig.view(s)


@router.put("")
def model_put(body: ModelIn, s: Session = Depends(db)):
    try:
        if body.provider == "azure":
            out = llmconfig.save(s, body.base_url, body.model, body.reasoning_effort, body.api_key, select=True)
        else:
            sub = candidate(body, s)
            check(sub)  # Test the exact credential and model before changing any active settings.
            out = llmconfig.choose(s, sub)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    s.commit()
    return out


@router.delete("")
def model_reset(s: Session = Depends(db)):
    out = llmconfig.reset(s)
    s.commit()
    return out


@router.post("/test")
def model_test(body: ModelIn, s: Session = Depends(db)):
    """Tries these values without saving them; a blank API key means the current one."""
    try:
        if body.provider != "azure":
            return check(candidate(body, s))
        return llmconfig.test(body.base_url, body.model, body.reasoning_effort, (body.api_key or "").strip() or settings.llm_api_key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
