"""What a question on an application form is about."""

import re
import unicodedata

from app.schemas.applying import FormField
from app.services.discovery.places import country_code

# First match wins, so narrow topics come before wide ones.
_TOPICS: list[tuple[str, str]] = [
    ("resume", r"^(resume|cv|curriculum vitae|lebenslauf)\b|\b(resume|cv)\b(?!.*cover)"),
    ("cover_letter", r"cover letter|motivation(al)? letter|anschreiben"),
    (
        "first_name",
        r"^(legal |preferred )?(first|given|fore) ?name\b(?! (and|&) last)|^vorname",
    ),
    ("last_name", r"^(legal )?(last|family|sur) ?name\b|^surname|^nachname"),
    ("preferred_name", r"preferred name|name .*(prefer|like us to (call|use))|nickname"),
    (
        "full_name",
        r"^((your|legal|full|candidate) )*name$|^(legal )?first (name )?(and|&) last name",
    ),
    ("email", r"\be ?mail\b"),
    (
        "phone",
        r"^((your|mobile|cell|contact) )*(phone|mobile|telephone|telefon|handy)( number| no)?\b",
    ),
    ("linkedin", r"\blinkedin\b"),
    ("github", r"\bgit ?hub\b"),
    ("portfolio", r"\bportfolio\b|(personal|other) (web ?site|site)|^web ?site"),
    # "Can you work there without sponsorship?" has the opposite answer of "Do you need it?".
    ("without_sponsorship", r"\bwithout\b.{0,60}\b(sponsor|visa)"),
    # Both in one question is too easy to read wrongly, so only the very same question counts.
    ("permission", r"^(?=.*\bsponsor)(?=.*(authori|eligible|right to))"),
    ("sponsorship", r"\bsponsor|visa (support|status|to (work|remain))|require .*\bvisa\b"),
    (
        "authorization",
        r"(authori[sz]ed|authori[sz]ation|eligible|legal(ly)? (right|able|entitled|permitted)|"
        r"right|permit(ted)?|entitled) (to|for) (legally )?work|work (permit|authori[sz]ation)",
    ),
    (
        "current_salary",
        r"\b(current|present|last|previous|existing) (\w+ ){0,3}(salary|ctc|compensation|pay)\b",
    ),
    ("salary", r"\bsalary|compensation expect|(expected|desired) (compensation|pay|ctc)|gehalt"),
    ("notice_period", r"notice period|kündigungsfrist"),
    (
        "start_date",
        r"(when|earliest|available|desired|soonest).{0,40}\b(start|join|begin)|start date|"
        r"availability date",
    ),
    ("relocation", r"\brelocat|willing to move"),
    (
        "how_heard",
        r"how did you (hear|find|learn)|hear(d)? about (us|this)|where did you (hear|find)",
    ),
    (
        "years_experience",
        r"^(total )?(how many )?years of (professional |work |relevant )?experience"
        r"( do you have)?$",
    ),
    ("current_company", r"^(current|present|most recent) (company|employer)"),
    ("current_title", r"^(current|present|most recent) (job )?(title|role|position)"),
    (
        "country",
        r"^country( of residence)?$|(current )?country of residence|"
        r"(which|what) country (do|are) you .*(live|reside|based|located)",
    ),
    (
        "location",
        r"^((your|current|home) )*(location|city)\b|"
        r"where are you (currently )?(based|located|living)|(which|what) city (do|are) you",
    ),
    ("nationality", r"\bnationality|citizenship"),
]
TOPICS = [(topic, re.compile(rule, re.I)) for topic, rule in _TOPICS]

# About the person rather than the work. In many countries such answers are voluntary.
_PERSONAL = re.compile(
    r"\bgender|\bsex\b|\brace\b|ethnic|hispanic|latin[oax]|veteran|disabilit|neurodiver|"
    r"sexual orientation|lgbt|transgender|pronoun|religio|\bage\b|how old|date of birth|"
    r"birth ?date|marital|pregnan|communities do you belong|indigenous|criminal|convict",
    re.I,
)
_CONSENT = re.compile(
    r"\bconsent|\bagree\b|i (hereby )?(certify|confirm|acknowledge|accept|understand|have read)|"
    r"privacy (policy|notice|statement)|terms (and|&) conditions|gdpr|data protection|"
    r"datenschutz|einwillig|signature|keep my (data|details)|marketing",
    re.I,
)
_SECRET = re.compile(
    r"social security|\bssn\b|passport (number|no)|bank (account|details)|credit card|\biban\b|"
    r"national (id|insurance)|aadhaar|\bpan (card|number)|tax id|password",
    re.I,
)
_OPEN = re.compile(
    r"\bwhy\b|describe|tell us|explain|what (interests|excites|motivates|makes you)|"
    r"proud|challeng|example of|share (a|an|your)|in your own words|elaborate|"
    r"what (is|was) (something|the)|cover letter|additional information|anything else|summari[sz]e",
    re.I,
)
# About this one job, such as days in its office. The same words mean something else elsewhere.
_THIS_JOB = re.compile(
    r"\b(this|the|our) ((\w+|office based) )?(role|position|job|vacancy|opening|requirements?|"
    r"offices?|location|schedule)\b|\b(in|the|from) office\b|\boffice based\b|\bon ?site\b|"
    r"\bhybrid\b|\bin person\b|\bcommut|\bdays? (per|a|each|every) week\b|\bshifts?\b|\bon ?call\b",
    re.I,
)
# These depend on where the job is.
PERMISSION = {"sponsorship", "authorization", "without_sponsorship", "permission"}
PER_COUNTRY = PERMISSION | {"salary", "relocation"}
# Known for sure from the profile, so they are not kept twice.
FROM_PROFILE = {
    "resume", "first_name", "last_name", "full_name", "email", "phone", "linkedin", "github",
    "portfolio", "country", "location", "current_company", "current_title",
}  # fmt: skip


def normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w+#]+", " ", text).split())


def depends_on_job(f: FormField) -> bool:
    return f.topic is None and bool(_THIS_JOB.search(re.sub(r"[-_/]+", " ", f.label)))


def is_secret(text: str) -> bool:
    return bool(_SECRET.search(text))


def topic_of(label: str) -> str | None:
    text = re.sub(r"[^\w\s./+#&-]+", " ", label)
    text = " ".join(re.sub(r"[-_/]+", " ", text).split())
    return next((topic for topic, rule in TOPICS if rule.search(text)), None)


def classify(field: FormField, name: str = "") -> FormField:
    label = field.label
    topic = topic_of(label)
    long_text = field.kind in ("text", "textarea") and (field.kind == "textarea" or len(label) > 60)
    if topic and field.kind == "file" and topic not in ("resume", "cover_letter", "portfolio"):
        topic = None
    if topic == "resume" and field.kind not in ("file", "textarea"):
        topic = None
    personal = bool(
        _PERSONAL.search(label)
        or field.kind == "checkbox"
        or _CONSENT.search(label)
        or _SECRET.search(label)
        or re.search(r"^eeo|gender|ethnic|veteran|disabil|^race$|pronoun|consent", name, re.I)
    )
    if topic in PERMISSION and field.kind != "checkbox":
        personal = False
    open_question = (
        long_text
        and not personal
        and bool(_OPEN.search(label))
        and topic in (None, "cover_letter", "resume")
        and topic != "resume"
    )
    if open_question:
        topic = "cover_letter" if topic == "cover_letter" else None
    return field.model_copy(
        update={
            "topic": None if personal else topic,
            "personal_choice": personal,
            "open_question": open_question,
        }
    )


def countries_in(text: str) -> set[str]:
    """Countries a question names, such as the United States in "authorized to work in the US"."""
    words = [w.strip(".,;:!?()\"'") for w in text.replace("/", " ").split()]
    found, at = set(), 0
    while at < len(words):
        for length in range(4, 0, -1):
            part = words[at : at + length]
            name = " ".join(part)
            if len(part) < length or not name[:1].isupper():
                continue
            # Two letters are a country only in capitals, and CV is a resume.
            if len(name.replace(".", "")) <= 3 and (not name.isupper() or name == "CV"):
                continue
            if code := country_code(name.replace(".", "") if length == 1 else name):
                found.add(code)
                at += length - 1
                break
        at += 1
    return found


def similarity(a: str, b: str) -> float:
    one, two = set(normal(a).split()), set(normal(b).split())
    return len(one & two) / len(one | two) if one and two else 0.0
