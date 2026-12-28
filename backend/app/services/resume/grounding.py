"""Check extracted content against the resume text, so nothing invented reaches the user.

Names, employers, titles, dates, skills and so on must literally occur in the source text.
Anything that does not is removed and reported as a warning.
"""

import re
import unicodedata
from typing import Any

from app.schemas.common import clean_url
from app.schemas.resume import ResumeContent

_WORD = re.compile(r"[^\W_]+(?:[+#]+)?")


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _squash(text: str) -> str:
    return "".join(ch for ch in _fold(text) if ch.isalnum() or ch in "+#")


class Grounder:
    def __init__(self, text: str, links: list[str]) -> None:
        source = "\n".join([text, *links])
        self._squashed = _squash(source)
        self._words = set(_WORD.findall(_fold(source)))
        self.warnings: list[str] = []

    def has(self, value: str) -> bool:
        squashed = _squash(value)
        if not squashed:
            return False
        if len(squashed) <= 3:  # "R", "Go", "C++": substring matching would accept anything
            return all(w in self._words for w in _WORD.findall(_fold(value)))
        return squashed in self._squashed

    def has_sentence(self, value: str) -> bool:
        """Longer text may be split by a page break, so allow small gaps but no new numbers."""
        if self.has(value):
            return True
        words = _WORD.findall(_fold(value))
        if not words or any(any(c.isdigit() for c in w) and w not in self._words for w in words):
            return False
        return sum(w in self._words for w in words) / len(words) >= 0.9

    def _reject(self, label: str, value: str) -> None:
        self.warnings.append(f"Removed {label} not found in the resume: {value[:80]}")

    def scalar(
        self, label: str, value: Any, limit: int = 200, sentence: bool = False
    ) -> str | None:
        if not isinstance(value, str) or not value.strip():
            return None
        value = value.replace("\x00", "").strip()
        if not (self.has_sentence(value) if sentence else self.has(value)):
            self._reject(label, value)
            return None
        return value[:limit]

    def many(
        self, label: str, values: Any, count: int, limit: int = 200, sentence: bool = False
    ) -> list[str]:
        kept = [self.scalar(label, v, limit, sentence) for v in values or []]
        return [v for v in kept if v][:count]

    def url(self, value: Any) -> str | None:
        found = self.scalar("link", value, 480)
        if not found:
            return None
        try:
            return clean_url(found)
        except ValueError:
            return None


def ground(raw: dict[str, Any], text: str, links: list[str]) -> tuple[ResumeContent, list[str]]:
    g = Grounder(text, links)
    out: dict[str, Any] = {
        key: g.scalar(key.replace("_", " "), raw.get(key))
        for key in ("full_name", "headline", "email", "phone", "location")
    }
    out["summary"] = g.scalar("summary", raw.get("summary"), 5000, sentence=True)
    out["links"] = list(dict.fromkeys(u for u in map(g.url, raw.get("links") or []) if u))[:15]
    out["skills"] = g.many("skill", raw.get("skills"), 200)
    out["skill_groups"] = [
        {
            "name": g.scalar("skill group", group.get("name")),
            "skills": g.many("skill", group.get("skills"), 200),
        }
        for group in (raw.get("skill_groups") or [])[:30]
    ]
    out["languages"] = g.many("language", raw.get("languages"), 30)
    out["achievements"] = g.many("achievement", raw.get("achievements"), 40, 1000, True)

    out["experience"] = []
    for item in (raw.get("experience") or [])[:40]:
        entry = {
            key: g.scalar(f"job {key.replace('_', ' ')}", item.get(key))
            for key in ("company", "title", "team", "location", "start_date", "end_date")
        }
        entry["is_current"] = bool(item.get("is_current"))
        entry["highlights"] = g.many("job detail", item.get("highlights"), 40, 1000, True)
        if entry["company"] or entry["title"]:
            out["experience"].append(entry)

    out["education"] = []
    for item in (raw.get("education") or [])[:20]:
        entry = {
            key: g.scalar(f"education {key.replace('_', ' ')}", item.get(key))
            for key in (
                "institution",
                "degree",
                "specialization",
                "start_date",
                "end_date",
                "grade",
            )
        }
        entry["achievements"] = g.many("education detail", item.get("achievements"), 20, 1000, True)
        if entry["institution"] or entry["degree"]:
            out["education"].append(entry)

    out["projects"] = []
    for item in (raw.get("projects") or [])[:40]:
        if name := g.scalar("project", item.get("name")):
            out["projects"].append(
                {
                    "name": name,
                    "description": g.scalar(
                        "project description", item.get("description"), 5000, True
                    ),
                    "technologies": g.many("project technology", item.get("technologies"), 40),
                    "url": g.url(item.get("url")),
                }
            )

    out["certifications"] = []
    for item in (raw.get("certifications") or [])[:40]:
        if name := g.scalar("certification", item.get("name")):
            out["certifications"].append(
                {
                    "name": name,
                    "issuer": g.scalar("certification issuer", item.get("issuer")),
                    "date": g.scalar("certification date", item.get("date")),
                }
            )
    return ResumeContent.model_validate(out), g.warnings[:50]
