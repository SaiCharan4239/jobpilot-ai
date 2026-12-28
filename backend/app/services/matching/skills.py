"""Find skills in text, treating different spellings as the same skill."""

import re
from functools import lru_cache
from pathlib import Path

# Short names that are also ordinary words need their exact spelling.
_EXACT = {"go", "r", "rest", "swift", "lean", "spring", "ml", "js", "sre", "rust", "tax", "cad"}


@lru_cache
def _vocabulary() -> tuple[dict[str, str], re.Pattern[str]]:
    names: dict[str, str] = {}
    for line in Path(__file__).with_name("skills.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            name, _, others = line.partition("|")
            for spelling in [name, *others.split(",")]:
                if spelling.strip():
                    names[spelling.strip().casefold()] = name.strip()
    return names, _pattern(names)


def _pattern(spellings: object) -> re.Pattern[str]:
    ordered = sorted(spellings, key=len, reverse=True)  # type: ignore[call-overload]
    options = "|".join(re.escape(s) for s in ordered)
    return re.compile(rf"(?<![\w.+#/&-])({options})(?![\w+#&]|-\w|\.\w)", re.I)


def canonical(skill: str) -> str:
    skill = " ".join(skill.split())
    return _vocabulary()[0].get(skill.casefold(), skill)


def _is_name(found: str) -> bool:
    key = found.casefold()
    if key not in _EXACT:
        return True
    if key == "go":
        return found == "Go"
    return found[0].isupper()


def find_skills(text: str) -> list[str]:
    """Known skills in the order they occur."""
    names, pattern = _vocabulary()
    found = (m[1] for m in pattern.finditer(text) if _is_name(m[1]) and not _ordinary(m, text))
    return list(dict.fromkeys(names[f.casefold()] for f in found))


def _ordinary(match: re.Match[str], text: str) -> bool:
    """`Go to market` and a sentence starting with `Rest` are not skills."""
    word = match[1].casefold()
    if word not in _EXACT:
        return False
    after = text[match.end() : match.end() + 12].lstrip(" -").casefold()
    if word == "go":
        return after.startswith(("to", "above", "beyond", "live", "the", "ahead", "through"))
    if word == "rest":
        return after.startswith(("of", "assured", "and", "easy"))
    if word == "lean":
        return after.startswith(("in", "on", "into", "team"))
    return False


def mentions(text: str, skills: list[str]) -> list[str]:
    """Which of these skills occur in the text, by their own name or a known spelling."""
    known = set(find_skills(text))
    out = []
    for skill in skills:
        name = canonical(skill)
        if name in known:
            out.append(name)
        elif name.casefold() not in _vocabulary()[0] and len(name) > 1:
            if _pattern([name]).search(text):
                out.append(name)
    return list(dict.fromkeys(out))
