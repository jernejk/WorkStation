"""Name crimes endpoints: who writes product names wrong, and how."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from saw.config import settings
from saw.crimes import SITE_URL, NameCrime, dictionary_info, scan_crimes
from saw.db import SessionLocal
from saw.models import Item, Project

router = APIRouter(prefix="/api/crimes")
CLASSES = ("customer", "partner", "internal", "microsoft", "unknown")
SOURCES = ("mail", "chat", "engage", "recap", "event", "file")


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return _aware(dt).astimezone(timezone.utc).isoformat() if dt else None


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=max(1, days))


def _rows(s: Session, days: int) -> list[NameCrime]:
    return s.query(NameCrime).filter(NameCrime.ts >= _since(days)).all()


def _key(c: NameCrime) -> tuple:
    return (c.source_kind, c.source_id, c.product, c.variant)


def _offences(rows: list[NameCrime]) -> tuple[list[NameCrime], Counter]:
    """Recent offences shows one line per wrong spelling per message, with how many times it's there ("×2 in this
    message"). Every one of those times is an offence everywhere else (GH#39). Returns the first occurrence of each,
    and how many times."""
    times: Counter = Counter(_key(c) for c in rows)
    first: dict[tuple, NameCrime] = {}
    for c in sorted(rows, key=lambda c: (c.position or 0, c.id or 0)):
        first.setdefault(_key(c), c)
    return list(first.values()), times


def _who(c: NameCrime) -> str:
    return (c.author_email or "").lower() or f"name:{(c.author_name or 'unknown').strip().lower()}"


def _monday(dt: datetime, tz: ZoneInfo) -> date:
    d = _aware(dt).astimezone(tz).date()
    return d - timedelta(days=d.weekday())


@router.get("/summary")
def summary(days: int = 90, s: Session = Depends(db)):
    rows = _rows(s, days)  # every time a name is written wrong is an offence (GH#39)
    entries, meta = dictionary_info(s)
    tz = ZoneInfo(settings.timezone)

    products: dict[str, dict] = {}
    variants: dict[str, Counter] = defaultdict(Counter)
    for c in rows:
        p = products.setdefault(c.product, {"product": c.product, "anchor": c.anchor, "count": 0})
        p["count"] += 1
        variants[c.product][c.variant] += 1
    by_product = sorted(products.values(), key=lambda p: (-p["count"], p["product"]))
    for p in by_product:
        p["variants"] = [{"variant": v, "count": n} for v, n in variants[p["product"]].most_common()]

    classes = Counter(c.author_class for c in rows)
    sources = Counter(c.source for c in rows)

    weeks: dict[date, Counter] = {}
    start = _monday(_since(days), tz)
    end = _monday(datetime.now(timezone.utc), tz)
    w = start
    while w <= end:
        weeks[w] = Counter()
        w += timedelta(days=7)
    for c in rows:
        weeks.setdefault(_monday(c.ts, tz), Counter())[c.author_class] += 1
    by_week = [{"week": w.isoformat(), **{k: weeks[w].get(k, 0) for k in CLASSES}} for w in sorted(weeks)]

    return {
        "total": len(rows),
        "people": len({_who(c) for c in rows}),
        "products": len(products),
        "worst_product": by_product[0]["product"] if by_product else None,
        "dictionary": {"source": meta["source"], "fetched_at": meta["fetched_at"], "terms": len(entries)},
        # Crimes can only be found in what's been collected; tell the page how far back that goes.
        "coverage_from": _iso(s.query(func.min(Item.ts)).scalar()),
        "by_product": by_product,
        "by_class": [{"author_class": k, "count": n} for k, n in classes.most_common()],
        "by_week": by_week,
        "by_source": [{"source": k, "count": n} for k, n in sources.most_common()],
    }


@router.get("/offenders")
def offenders(days: int = 90, limit: int = Query(20, ge=1, le=500), s: Session = Depends(db)):
    groups: dict[str, list[NameCrime]] = defaultdict(list)
    for c in _rows(s, days):  # every time a name is written wrong is an offence (GH#39)
        groups[_who(c)].append(c)
    out = []
    for crimes in groups.values():
        crimes.sort(key=lambda c: _aware(c.ts))
        last = crimes[-1]
        name = next((c.author_name for c in reversed(crimes) if c.author_name), None)
        sheet = Counter((c.product, c.variant) for c in crimes).most_common()
        fav, fav_n = sheet[0]
        out.append({
            "name": name or last.author_email or "Unknown",
            "email": last.author_email,
            "author_class": last.author_class,
            "domain": last.author_domain,
            "count": len(crimes),
            "messages": len({(c.source_kind, c.source_id) for c in crimes}),
            "favourite": {"product": fav[0], "variant": fav[1], "count": fav_n},
            # Every product and spelling they've got wrong, most often first.
            "crimes": [{"product": p, "variant": v, "count": n} for (p, v), n in sheet],
            "products": len({c.product for c in crimes}),
            "last_ts": _iso(last.ts),
        })
    out.sort(key=lambda o: (-o["count"], o["name"].lower()))
    return out[:limit]


@router.get("")
def list_crimes(
    days: int = 90,
    product: str | None = None,
    author_class: str | None = None,
    email: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    s: Session = Depends(db),
):
    q = s.query(NameCrime).filter(NameCrime.ts >= _since(days))
    if product:
        q = q.filter((NameCrime.product == product) | (NameCrime.anchor == product))
    if author_class:
        q = q.filter(NameCrime.author_class == author_class)
    if email:
        q = q.filter(func.lower(NameCrime.author_email) == email.strip().lower())
    rows, times = _offences(q.order_by(NameCrime.ts.desc(), NameCrime.id.desc()).limit(limit * 5).all())
    rows = sorted(rows, key=lambda c: (_aware(c.ts), c.id), reverse=True)[:limit]
    names = {p.id: p.name for p in s.query(Project).all()}
    return [
        {
            "id": c.id,
            "ts": _iso(c.ts),
            "product": c.product,
            "anchor": c.anchor,
            "variant": c.variant,
            "times": times[_key(c)],
            "snippet": c.snippet,
            "author_name": c.author_name,
            "author_email": c.author_email,
            "author_class": c.author_class,
            "source": c.source,
            "thread_key": c.thread_key,
            "project": names.get(c.project_id) if c.project_id else None,
            "web_url": c.web_url,
            "correction_url": f"{SITE_URL}/#{c.anchor}",
        }
        for c in rows
    ]


@router.post("/rescan")
def rescan(s: Session = Depends(db)):
    stats = scan_crimes(s, full=True)
    s.commit()
    return stats
