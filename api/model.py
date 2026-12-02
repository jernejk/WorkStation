"""Settings → AI model: the language model's endpoint, deployment, reasoning effort and API key."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saw import llmconfig
from saw.config import settings
from saw.db import SessionLocal

router = APIRouter(prefix="/api/settings/model")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class ModelIn(BaseModel):
    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""
    api_key: str | None = None  # blank: keep the current key


@router.get("")
def model_get(s: Session = Depends(db)):
    return llmconfig.view(s)


@router.put("")
def model_put(body: ModelIn, s: Session = Depends(db)):
    try:
        out = llmconfig.save(s, body.base_url, body.model, body.reasoning_effort, body.api_key)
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
def model_test(body: ModelIn):
    """Tries these values without saving them; a blank API key means the current one."""
    try:
        return llmconfig.test(body.base_url, body.model, body.reasoning_effort, (body.api_key or "").strip() or settings.llm_api_key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
