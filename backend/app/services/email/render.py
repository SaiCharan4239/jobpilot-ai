"""Email templates: one HTML and one plain text file each, in `templates/`."""

import uuid
from pathlib import Path

import pycountry
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.core.config import get_settings
from app.models import Job, JobMatch, UserCompany
from app.services.email.unsubscribe import Stop, page_url

VERSION = "1"
_folder = FileSystemLoader(Path(__file__).parent / "templates")
_html = Environment(loader=_folder, autoescape=True, undefined=StrictUndefined, trim_blocks=True)
# Plain text, where escaping would show up as &amp;
_text = Environment(
    loader=_folder,
    autoescape=False,  # noqa: S701
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)

SPONSORSHIP = {
    "confirmed": "Visa sponsorship stated",
    "likely": "Registered visa sponsor",
    "unverified": "Sponsorship not known",
    "unavailable": "No visa sponsorship",
}
ELIGIBILITY = {
    "eligible": "You can work there",
    "needs_sponsorship": "You need sponsorship",
    "needs_verification": "Check whether you may work there",
    "not_eligible": "Not open to you",
}


def country(code: str) -> str:
    found = pycountry.countries.get(alpha_2=code)
    return getattr(found, "common_name", None) or found.name if found else code


def card(job: Job, follow: UserCompany, match: JobMatch) -> dict:
    places = job.locations[:3]
    more = len(job.locations) - len(places)
    return {
        "title": job.title,
        "company": follow.name,
        "location": ", ".join(places) + (f" and {more} more" if more > 0 else ""),
        "score": match.score,
        "sponsorship": SPONSORSHIP[match.sponsorship],
        "sponsored": match.sponsorship == "confirmed",
        "eligibility": ELIGIBILITY[match.eligibility],
        "url": f"{get_settings().frontend_url}/jobs/{job.id}",
        "apply_url": job.apply_url or job.url,
    }


def render(template: str, user_id: uuid.UUID, stop: Stop, **values: object) -> dict[str, str]:
    s = get_settings()
    context = {
        "app": s.app_name,
        "base": s.frontend_url,
        "unsubscribe_url": page_url(user_id, stop),
        **values,
    }
    return {
        "text": _text.get_template(f"{template}.txt").render(context).strip() + "\n",
        "html": _html.get_template(f"{template}.html").render(context),
    }
