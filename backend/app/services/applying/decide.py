"""Decide each answer of a form without asking, or find that the user has to be asked."""

import re

from app.models import ApplySettings, Job
from app.schemas.applying import Answer, FormField
from app.services.applying import drafts
from app.services.applying.answers import Known, find, problem
from app.services.applying.questions import normal
from app.services.matching.person import Person

_RATHER_NOT = re.compile(
    r"prefer not|(do not|don['’]?t|not) (wish|want) to|decline|rather not|choose not|"
    r"no answer|keine angabe|i do not want to answer",
    re.I,
)
# Statements that many forms require. Marketing and longer storage are never agreed to.
_STATEMENT = re.compile(
    r"privacy|data protection|datenschutz|gdpr|terms|true|accurate|correct|complete|certif|"
    r"process(ing)? (of )?(my|your|the) (personal )?(data|information)|acknowledge",
    re.I,
)
_MORE_THAN_NEEDED = re.compile(
    r"marketing|newsletter|talent (pool|community)|future (opportunit|position|job|role|opening)|"
    r"keep (my|your) (data|details|information)|other (jobs|positions|roles)|sms|text messages|"
    r"background check|arbitration|third part",
    re.I,
)


def _by_rule(f: FormField, settings: ApplySettings) -> Answer:
    """What the user settled once for all applications."""
    if f.kind == "checkbox":
        fine = _STATEMENT.search(f.label) and not _MORE_THAN_NEEDED.search(f.label)
        if settings.accept_statements and fine:
            note = "You let JobPilot confirm required statements like this."
            return Answer(value=True, source="rule", note=note)
        return Answer()
    if settings.decline_personal and f.kind in ("select", "multi"):
        hits = [o for o in f.options if _RATHER_NOT.search(o)]
        if len(hits) == 1:
            value = [hits[0]] if f.kind == "multi" else hits[0]
            return Answer(value=value, source="rule", note="You prefer not to answer this.")
    # A list with a single entry, such as "I agree", is a statement as well.
    if f.kind in ("select", "multi") and len(f.options) == 1 and settings.accept_statements:
        text = f"{f.label} {f.options[0]}"
        if _STATEMENT.search(text) and not _MORE_THAN_NEEDED.search(text):
            return Answer(
                value=[f.options[0]] if f.kind == "multi" else f.options[0], source="rule"
            )
    return Answer()


def is_open(f: FormField, answer: Answer | None) -> bool:
    """Whether the user has to answer, or to look at the answer, before anything is sent."""
    return f.required and (answer is None or answer.empty() or answer.check)


def answer_all(
    fields: list[FormField],
    given: dict[str, Answer],
    known: Known,
    settings: ApplySettings,
    job: Job,
    person: Person,
    wanted_skills: list[str],
) -> dict[str, Answer]:
    """An entry for every field. What is optional and not certain stays empty."""
    out: dict[str, Answer] = {}
    for f in fields:
        own = given.get(f.key)
        if own and own.source == "you" and not own.check and problem(f, own.value) is None:
            out[f.key] = own
            continue
        found = find(f, known)
        if found.empty() and f.required and f.personal_choice:
            found = _by_rule(f, settings)
        out[f.key] = found
    unanswered = [
        f for f in fields
        if out[f.key].empty() and not f.personal_choice and (f.required or f.open_question)
        and f.kind not in ("file", "checkbox")
    ]  # fmt: skip
    if unanswered:
        out |= drafts.prepare(unanswered, job, person, wanted_skills)
    for f in fields:
        if out[f.key].check and not f.required:
            out[f.key] = Answer()
    return out


def page_shows(title: str, page_text: str) -> bool:
    """Whether a page is about this job: most words of the title are on it."""
    words = [w for w in normal(title).split() if len(w) > 1]
    text = set(normal(page_text).split())
    return not words or sum(w in text for w in words) >= 0.6 * len(words)


def same_person(a: str | None, b: str | None) -> bool:
    """Names match if they share a part: `Ana Kovac` and `Kovac, Ana Maria`."""
    if not a or not b:
        return True  # nothing to compare
    return bool({w for w in normal(a).split() if len(w) > 1} & set(normal(b).split()))
