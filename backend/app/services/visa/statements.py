"""What a job posting itself says about sponsorship, work authorization and relocation.

Works sentence by sentence and keeps the sentence as evidence. Anything unclear is left out.
"""

import re
from typing import Literal

from pydantic import BaseModel

Signal = Literal[
    "offers",  # says it sponsors
    "may_offer",  # sponsors in some cases
    "refuses",  # says it does not sponsor
    "requires_authorization",  # work authorization must already exist
    "requires_citizenship",
    "requires_clearance",  # a security clearance, which often needs citizenship or long residence
    "relocation",  # helps with moving
]


class Statement(BaseModel):
    signal: Signal
    quote: str
    country: str | None = None  # None: applies wherever the job is


_VISA = r"(?:visas?|immigration|work permits?|work authori[sz]ation|h-?1b|skilled worker|blue card)"
_NEAR = r"\W+(?:[\w'\u2019]+\W+){0,5}?"
# "Sponsorship" also means events and executives, so it has to be about visas or about this job.
_SPONSOR = re.compile(
    rf"\b{_VISA}{_NEAR}sponsor|\bsponsor\w*{_NEAR}{_VISA}\b|"
    r"\bsponsorship\b.{0,40}\b(this|the) (role|position|job)\b|"
    r"\b(offer|provide|require|need|support|without|future|employment|employer)\w* sponsorship\b"
    r"(?! (deal|package|program|opportunit|offer))|"
    r"\bsponsorship (is |are )?(not |un)?(available|offered|provided|possible)",
    re.I,
)
# What the person hired will do, not what the employer offers.
_DUTY = re.compile(
    r"^(manag|overs|administ|coordinat|build|lead|own|act |evaluat|advis|partner|driv)|"
    r"\b(you will|you.ll) (manage|oversee|administer|work|lead|own)|the team|sponsored visas",
    re.I,
)
_OTHER_SPONSOR = re.compile(
    r"executive sponsor|project sponsor|sponsored? (event|content|research|program|bank)|"
    r"sponsorship (deal|package|opportunit\w+|activation|sales|strateg\w+|partner\w*)|"
    r"(event|brand|sports?|corporate|conference|marketing) sponsorship",
    re.I,
)
_NEGATIVE = re.compile(
    r"\b(not|no|unable|cannot|can't|won't|don't|doesn't|aren't|isn't|never|neither|nor|without|"
    r"ineligible|unavailable)\b",
    re.I,
)
_LIMITED = re.compile(
    r"\b(every|all|some|certain|select|case[- ]by[- ]case|may|might|where (possible|eligible)|"
    r"depending|depends|consider(ed)?|limited|if (needed|eligible|you))\b",
    re.I,
)
_OFFER = re.compile(
    r"\b(we|company|employer|will|can|do|does|able|happy|willing|offer\w*|provid\w+|available|"
    r"open to|support\w*|eligible for|includ\w+|yes)\b",
    re.I,
)
_AUTHORIZATION = re.compile(
    r"(must|required?|need|should|only consider|only accept|applicants?|candidates?)\b.{0,80}"
    r"(right to work|work authori[sz]ation|authori[sz]ed to work|authori[sz]ation to work|"
    r"legally (work|authori[sz]ed|entitled)|(valid|existing|unrestricted) work (permit|visa)|"
    r"eligible to work|permission to work|permitted to work)",
    re.I,
)
_CITIZEN = re.compile(
    r"(must be|requires?|required|only|need to be)\b.{0,60}\b(citizens?(hip)?)\b|"
    r"\bcitizenship (is )?required\b",
    re.I,
)
_CLEARANCE = re.compile(r"\bsecurity clearance\b|\bclearance (is )?required\b", re.I)
_OPTIONAL = re.compile(
    r"beneficial|not (necessary|required|needed)|preferred|a plus|nice to have|desirable|"
    r"interested in|encourage",
    re.I,
)
_EQUAL = re.compile(
    r"regardless|discriminat|equal opportunit|protected (veteran|class)|status", re.I
)
_RELOCATION = re.compile(
    r"relocation (assistance|support|package|stipend|bonus|benefits?|allowance|budget)|"
    r"(help|support|assist)\w* (you )?(with|to) (your )?(relocat\w+|mov(e|ing) to)",
    re.I,
)
_COUNTRY_WORDS = (
    ("US", r"\b(U\.S\.A?\.?|US|USA|United States)(?!\w)"),
    ("GB", r"\b(U\.K\.|UK|United Kingdom|Great Britain)(?!\w)"),
    ("CA", r"\bCanad(a|ian)\b"),
    ("AU", r"\bAustralian?\b"),
    ("DE", r"\bGerman(y)?\b"),
    ("NL", r"\b(Netherlands|Dutch)\b"),
    ("IE", r"\b(Ireland|Irish)\b"),
    ("IN", r"\bIndian?\b"),
    ("SG", r"\bSingapore(an)?\b"),
    ("ES", r"\b(Spain|Spanish)\b"),
    ("JP", r"\bJapan(ese)?\b"),
    ("FR", r"\b(France|French)\b"),
    ("AE", r"\b(UAE|United Arab Emirates)\b"),
)


def _country(sentence: str) -> str | None:
    found = [code for code, words in _COUNTRY_WORDS if re.search(words, sentence)]
    return found[0] if len(found) == 1 else None


def _sentences(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.lstrip("#- ").strip()
        out += re.split(r"(?<=[.!?;])\s+(?=[A-Z(])", line)
    return [s.strip() for s in out if 10 < len(s.strip())]


def _signal(sentence: str) -> Signal | None:
    if _SPONSOR.search(sentence):
        if not _OTHER_SPONSOR.search(sentence) and not _DUTY.search(sentence):
            limited = _LIMITED.search(sentence)
            if _NEGATIVE.search(sentence):
                # "not every role" and "without sponsorship" mean different things
                every = re.search(r"\b(every|all|always|guarantee)\b", sentence, re.I)
                no_need = re.search(r"without\b.{0,60}\bsponsor", sentence, re.I)
                return "may_offer" if every and not no_need else "refuses"
            if limited:
                return "may_offer"
            if _OFFER.search(sentence):
                return "offers"
    if _OPTIONAL.search(sentence):
        return None
    if _CITIZEN.search(sentence) and not _EQUAL.search(sentence):
        return "requires_citizenship"
    if _CLEARANCE.search(sentence):
        return "requires_clearance"
    if _AUTHORIZATION.search(sentence) and not re.search(r"\bnot (need|require)", sentence, re.I):
        return "requires_authorization"
    return None


def find_statements(text: str) -> list[Statement]:
    out: dict[tuple[str, str | None], Statement] = {}
    for sentence in _sentences(text):
        if sentence.endswith("?"):
            continue
        quote = sentence[:500]
        # "We can sponsor visas for the UK (not Spain)"
        sentence = re.sub(r"\((not|except|excluding)\b[^)]*\)", "", sentence, flags=re.I)
        signals = [_signal(sentence)]
        if _RELOCATION.search(sentence) and not _NEGATIVE.search(sentence):
            signals.append("relocation")
        for signal in signals:
            if signal:
                item = Statement(signal=signal, quote=quote, country=_country(sentence))
                out.setdefault((signal, item.country), item)
    return list(out.values())
