"""Clean job descriptions, and pull out the parts that follow fixed patterns.

This is rule-based. It records what the text states and leaves the rest empty.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, NavigableString, Tag

MAX_LENGTH = 60_000
_BLOCKS = {"p", "div", "section", "article", "table", "tr", "blockquote", "ul", "ol", "header"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


def html_to_text(html: str) -> str:
    """Plain text with `## ` headings and `- ` bullets. No markup from the source survives."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "template"]):
        tag.decompose()
    lines: list[str] = [""]

    def newline(prefix: str = "") -> None:
        if lines[-1].strip(" -#"):
            lines.append(prefix)
        elif prefix:
            lines[-1] = prefix
        # else: already on a fresh line, or on a bullet whose text starts in an inner tag

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:  # not comments
                    lines[-1] += re.sub(r"\s+", " ", str(child))
            elif isinstance(child, Tag):
                if child.name == "br":
                    newline()
                elif child.name == "li":
                    newline("- ")
                    walk(child)
                    lines.append("")
                elif child.name in _HEADINGS or _is_bold_line(child):
                    lines.append("## " + " ".join(child.get_text(" ").split()))
                    lines.append("")
                elif child.name in _BLOCKS:
                    newline()
                    walk(child)
                    newline()
                else:
                    walk(child)

    walk(soup)
    out: list[str] = []
    for line in lines:
        text = " ".join(line.replace("\x00", "").split())
        if line.startswith("- ") and text != "-":
            text = f"- {text.lstrip('-•· ').strip()}"
        elif re.match(r"[•·▪◦●]\s*\S", text):
            text = f"- {text.lstrip('•·▪◦● ')}"
        if text and text not in ("-", "##"):
            out.append(text)
    return "\n".join(out)[:MAX_LENGTH]


def _is_bold_line(tag: Tag) -> bool:
    """A paragraph that is entirely bold is used as a heading in most postings."""
    if tag.name not in ("p", "div"):
        return False
    text = tag.get_text().strip()
    if not 2 < len(text) < 90 or text.endswith("."):
        return False
    bold = "".join(b.get_text() for b in tag.find_all(["strong", "b"], recursive=True))
    return len(bold.strip()) >= len(text)


_PREFERRED = re.compile(
    r"nice[- ]to[- ]have|preferred|bonus|desirable|desired|ideally|a plus|pluses|extra credit|"
    r"good to have|stand out",
    re.I,
)
_REQUIRED = re.compile(
    r"requirement|we require|qualification|"
    r"what you('ll| will)? (need|bring|have)|what we('re| are)? look|"
    r"who you are|about you|must[- ]have|your (profile|skills|experience|background)|"
    r"you (have|bring|might|may|should|are|will need)|skills|minimum|we expect|"
    r"looking for|essential",
    re.I,
)
_NUMBER = {
    w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())
}
_YEARS = re.compile(
    rf"\b(\d{{1,2}}|{'|'.join(_NUMBER)})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{{1,2}}\s*\+?\s*)?"
    r"(?:years?|yrs?)\b(?P<after>.{0,80})",
    re.I,
)
_DEGREE = re.compile(
    r"\b(bachelor|master|ph\.?d|doctorate|degree|diploma|b\.?sc|m\.?sc|mba|b\.?tech|"
    r"high school|undergraduate|graduate degree)\b",
    re.I,
)


@dataclass
class Details:
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    min_years: int | None = None
    education: str | None = None


def _years(line: str) -> int | None:
    match = _YEARS.search(line)
    if not match or not re.search(r"experience|working|in a|in an|as a|of ", line, re.I):
        return None
    if re.match(r"\s*(ago|old)", match["after"]):
        return None
    raw = match[1].lower()
    value = _NUMBER.get(raw, int(raw) if raw.isdigit() else 99)
    return value if 0 < value <= 25 else None


def extract_details(text: str) -> Details:
    found = Details()
    section: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("## ") or (line.endswith(":") and len(line) < 80):
            section = (
                found.preferred
                if _PREFERRED.search(line)
                else found.required
                if _REQUIRED.search(line)
                else None
            )
        elif line.startswith("- ") and section is not None and len(section) < 40:
            item = line[2:][:600]
            target = found.preferred if _PREFERRED.search(item[:40]) else section
            target.append(item)
    for line in found.required:
        if (years := _years(line)) is not None:
            found.min_years = years
            break
    found.education = next((line[:300] for line in found.required if _DEGREE.search(line)), None)
    return found


def title_key(title: str) -> str:
    """Normalized title for matching and duplicates, padded so whole words can be searched."""
    text = unicodedata.normalize("NFKD", title).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\((?:m|f|w|d|x|h|all genders|/|\||\s|-|\*)+\)", " ", text)
    for pattern, word in (
        (r"\bback[- ]end\b", "backend"),
        (r"\bfront[- ]end\b", "frontend"),
        (r"\bfull[- ]stack\b", "fullstack"),
        (r"\bdev[- ]ops\b", "devops"),
        (r"\bsr\b\.?", "senior"),
        (r"\bjr\b\.?", "junior"),
    ):
        text = re.sub(pattern, word, text)
    return f" {' '.join(re.findall(r'[^\W_]+[+#]*', text))} "


_LEVELS = (
    ("intern", r"intern|internship|trainee|apprentice|werkstudent|working student|praktikum"),
    ("executive", r"chief|vp|vice president|cto|cfo|ceo|coo|cmo|managing director"),
    # "Manager" alone says little: product and account managers often manage no one.
    (
        "lead",
        r"lead|head|director|supervisor|manager of|(?:engineering|senior|general|people) manager",
    ),
    ("senior", r"senior|staff|principal|expert|iii|iv"),
    ("entry", r"junior|graduate|entry level|new grad|associate|i"),
    ("mid", r"mid|mid level|intermediate|ii"),
)


def level_of(title: str) -> str | None:
    """Level, only where the title says so."""
    key = title_key(title)
    for level, words in _LEVELS:
        if re.search(rf" (?:{words}) ", key):
            return level
    return None


# Words in a target role that describe level, not the job itself.
_LEVEL_WORDS = set(
    "senior junior lead principal staff mid entry level "
    "i ii iii iv v 1 2 3 4 5 of and the a in".split()
)


def role_words(role: str) -> list[str]:
    words = title_key(role).split()
    return [w for w in words if w not in _LEVEL_WORDS] or words
