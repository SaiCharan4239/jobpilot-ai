"""Official registers of employers that may sponsor workers.

United Kingdom: Home Office, register of licensed sponsors: workers (Open Government Licence).
Netherlands: IND, public register of recognised sponsors for regular labour and highly skilled
migrants.
"""

import csv
import io
import json
import logging
import re
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from bs4 import BeautifulSoup
from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from app.connectors.http import FetchError, get_file
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import RegisteredSponsor, SponsorRegister

log = logging.getLogger(__name__)
MAX_BYTES = 60 * 1024 * 1024
RETRY_AFTER = timedelta(hours=6)
_LEGAL = re.compile(
    r"\b(limited|ltd|plc|llp|llc|inc|incorporated|corp|corporation|gmbh|ag|se|sa|b\.?\s?v\.?|"
    r"n\.?\s?v\.?|co\.?\s?operatie|u\.?k\.?|united kingdom|nederland|netherlands|holland|"
    r"europe|emea|international|holdings?|group|company)(?!\w)",
    re.I,
)
_TRADING_AS = re.compile(r"\s+(?:t/a|t\.a\.|trading as|h\.?o\.?d\.?n\.?)\s+", re.I)


@dataclass
class Entry:
    name: str
    routes: list[str]


@dataclass
class Source:
    country: str
    name: str
    url: str
    load: Callable[[], tuple[list[Entry], date | None]]
    minimum: int  # fewer entries than this mean that the format has changed


def name_key(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).casefold()
    folded = "".join(c for c in folded if not unicodedata.combining(c)).replace("&", " and ")
    short = " ".join(re.findall(r"[^\W_]+", _LEGAL.sub(" ", folded)))
    return short or " ".join(re.findall(r"[^\W_]+", folded))


def parse_uk(raw: bytes) -> list[Entry]:
    """Routes for which an employer sponsors skilled workers. B-rated employers cannot sponsor
    new workers, so they are left out."""
    found: dict[str, Entry] = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        route = (row.get("Route") or "").strip()
        rating = row.get("Type & Rating") or ""
        name = " ".join((row.get("Organisation Name") or "").split())
        if name and route in ("Skilled Worker", "Scale-up") and "B rating" not in rating:
            entry = found.setdefault(name.casefold(), Entry(name, []))
            if route not in entry.routes:
                entry.routes.append(route)
    return list(found.values())


def _load_uk() -> tuple[list[Entry], date | None]:
    listing = json.loads(
        get_file(
            "https://www.gov.uk/api/content/government/publications/"
            "register-of-licensed-sponsors-workers",
            2 * 1024 * 1024,
        )
    )
    url = next(
        a["url"]
        for a in listing["details"]["attachments"]
        if a["url"].startswith("https://assets.publishing.service.gov.uk/")
        and a["url"].endswith(".csv")
    )
    published = datetime.fromisoformat(listing["public_updated_at"]).date()
    return parse_uk(get_file(url, MAX_BYTES)), published


def parse_nl(raw: bytes) -> tuple[list[Entry], date | None]:
    page = raw.decode("utf-8", "replace")
    names = [
        " ".join(cell.get_text(" ").split())
        for cell in BeautifulSoup(page, "html.parser").select("table tbody tr > :first-child")
    ]
    stated = re.search(r"last updated on\s+(\d{1,2} \w+ \d{4})", page)
    published = datetime.strptime(stated[1], "%d %B %Y").date() if stated else None
    unique = {n.casefold(): Entry(n, ["Highly skilled migrant"]) for n in names if n}
    return list(unique.values()), published


_NL_URL = (
    "https://ind.nl/en/public-register-recognised-sponsors/"
    "public-register-regular-labour-and-highly-skilled-migrants"
)
SOURCES = {
    "GB": Source(
        "GB",
        "UK Home Office register of licensed sponsors",
        "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers",
        _load_uk,
        20_000,
    ),
    "NL": Source(
        "NL",
        "IND public register of recognised sponsors",
        _NL_URL,
        lambda: parse_nl(get_file(_NL_URL, MAX_BYTES)),
        2_000,
    ),
}


def store(db: Session, country: str, entries: list[Entry], published: date | None) -> None:
    register = db.get_one(SponsorRegister, country)
    db.execute(delete(RegisteredSponsor).where(RegisteredSponsor.country == country))
    rows = []
    for entry in entries:
        names = (
            [entry.name, *_TRADING_AS.split(entry.name)]
            if (_TRADING_AS.search(entry.name))
            else [entry.name]
        )
        for part in names if len(names) == 1 else names[1:]:
            if key := name_key(part):
                rows.append(
                    {
                        "id": uuid.uuid4(),
                        "country": country,
                        "name": entry.name[:300],
                        "name_key": key[:300],
                        "is_trade_name": part != entry.name,
                        "routes": entry.routes,
                    }
                )
    for start in range(0, len(rows), 5000):
        db.execute(insert(RegisteredSponsor), rows[start : start + 5000])
    register.entries = len(entries)
    register.published_on = published
    register.imported_at = datetime.now(UTC)
    register.last_error = None


def refresh_registers() -> None:
    """Download registers that are missing or old. A failed download keeps the previous one."""
    settings = get_settings()
    if not settings.sponsor_registers_enabled:
        return
    for source in SOURCES.values():
        with SessionLocal() as db:
            key = int.from_bytes(source.country.encode())
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(7003, :k)"), {"k": key}):
                continue
            register = db.get(SponsorRegister, source.country)
            now = datetime.now(UTC)
            if register and register.checked_at:
                age = now - register.checked_at
                limit = timedelta(days=settings.sponsor_register_max_age_days)
                if age < (RETRY_AFTER if register.last_error else limit):
                    continue
            if register is None:
                register = SponsorRegister(country=source.country)
                db.add(register)
                db.flush()
            register.checked_at = now
            try:
                entries, published = source.load()
                if len(entries) < source.minimum:
                    raise FetchError("The register has an unexpected format.")
                store(db, source.country, entries, published)
            except Exception as exc:
                log.exception("Sponsor register %s could not be read", source.country)
                register.last_error = str(exc)[:300]
            db.commit()


@dataclass
class Listing:
    country: str
    names: list[str]
    exact: bool  # same name apart from legal form, or only a similar beginning
    published_on: date | None


def look_up(db: Session, company_name: str) -> list[Listing]:
    """Registered employers with this name. A name is not proof that it is the same employer."""
    key = name_key(company_name)
    if len(key) < 2:
        return []
    out = []
    for register in db.scalars(select(SponsorRegister).where(SponsorRegister.entries > 0)):
        base = select(RegisteredSponsor.name).where(RegisteredSponsor.country == register.country)
        exact = list(db.scalars(base.where(RegisteredSponsor.name_key == key).limit(5)))
        similar = []
        if not exact and len(key) >= 4:
            similar = list(
                db.scalars(
                    base.where(RegisteredSponsor.name_key.startswith(f"{key} ", autoescape=True))
                    .order_by(RegisteredSponsor.name_key)
                    .limit(5)
                )
            )
        if exact or similar:
            names = list(dict.fromkeys(exact or similar))
            out.append(Listing(register.country, names, bool(exact), register.published_on))
    return out
