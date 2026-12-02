"""History backfill endpoints: ask the worker to fetch older mail and chats, and watch it go."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from saw import history
from saw.db import SessionLocal

router = APIRouter(prefix="/api/history")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class HistoryIn(BaseModel):
    days: int = Field(365, ge=15, le=730)


@router.get("")
def get_history(s: Session = Depends(db)):
    st = history.current(s)
    s.commit()
    return history.progress(st)


@router.post("")
def start_history(body: HistoryIn, s: Session = Depends(db)):
    history.request(s, body.days)
    st = history.current(s)
    s.commit()
    return history.progress(st)


@router.post("/cancel")
def cancel_history(s: Session = Depends(db)):
    history.cancel(s)
    st = history.current(s)
    s.commit()
    return history.progress(st)
