"""Score a job for a person. Plain arithmetic, so every point can be explained.

Suitability (the score) and eligibility (may this person take the job) are kept apart. A high score
never hides that the job is not open to the person.
"""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from app.models import Job
from app.services.discovery.describe import role_words, title_key
from app.services.discovery.jobs_text import country_names
from app.services.matching.analyze import Requirements
from app.services.matching.person import Person
from app.services.matching.skills import canonical, mentions
from app.services.visa.classify import ORDER, Sponsorship, classify

Criterion = Literal["skills", "experience", "education", "role", "location", "seniority"]
Eligibility = Literal["eligible", "needs_sponsorship", "needs_verification", "not_eligible"]
LEVELS = ["intern", "entry", "mid", "senior", "lead", "executive"]
LEVEL_NAMES = {
    "intern": "internship",
    "entry": "entry level",
    "mid": "mid level",
    "senior": "senior",
    "lead": "lead or manager",
    "executive": "executive",
}
EDUCATION = ["school", "a diploma", "a bachelor's degree", "a master's degree", "a doctorate"]
# With less than this share of the criteria known, a number would mislead.
MINIMUM_KNOWN = 45


class Part(BaseModel):
    criterion: Criterion
    weight: int
    score: int | None  # None: the posting or the profile does not say enough
    text: str


class Country(BaseModel):
    country: str | None
    sponsorship: Sponsorship
    reason: str
    authorized: bool


def category_of(score: int | None, eligibility: str) -> str:
    """One label for a job. Eligibility comes first, so a good score never hides a restriction."""
    if eligibility in ("not_eligible", "needs_verification"):
        return eligibility
    if score is None:
        return "needs_verification"
    bands = ((85, "excellent"), (70, "strong"), (50, "moderate"), (0, "low"))
    return next(name for low, name in bands if score >= low)


def recommendation(score: int | None, eligibility: str) -> str:
    if eligibility == "not_eligible":
        return "This job is not open to you, as far as the posting shows."
    fit = (
        "The posting says too little to judge how well it fits."
        if score is None
        else "It fits you very well."
        if score >= 85
        else "It is a good fit."
        if score >= 70
        else "It fits in part. Look at what is missing before you decide."
        if score >= 50
        else "It is not a close fit."
    )
    return {
        "needs_verification": f"{fit} Check first whether you may take this job.",
        "needs_sponsorship": f"{fit} You need a visa, and the employer says that it sponsors.",
    }.get(eligibility, fit)


class Result(BaseModel):
    score: int | None
    known_weight: int
    parts: list[Part]
    skills_matched: list[str] = Field(default_factory=list)
    skills_missing: list[str] = Field(default_factory=list)
    eligibility: Eligibility
    eligibility_reason: str
    sponsorship: Sponsorship
    countries: list[Country] = Field(default_factory=list)


@dataclass
class Similarity:
    """Cosine similarity from the embedding model, or None without it."""

    role: float | None = None
    role_name: str | None = None
    work: float | None = None


def _scale(value: float, low: float, high: float) -> float:
    return float(np.clip((value - low) / (high - low), 0, 1)) * 100


def _skills(job: Job, need: Requirements, person: Person, extra: set[str]):
    # Skills of this person that the posting names, also ones the general list does not know.
    named = [s.casefold() for s in mentions(f"{job.title}\n{job.description or ''}", person.skills)]
    own = {s.casefold() for s in person.skills} | extra
    required, preferred = list(need.required_skills), list(need.preferred_skills)
    known = {s.casefold() for s in [*required, *preferred]}
    names = {s.casefold(): s for s in person.skills}
    bonus = [names[n] for n in named if n in names and n not in known]
    if not need.clear_sections:
        required += bonus
    matched = [s for s in required if s.casefold() in own]
    liked = [s for s in preferred if s.casefold() in own]
    missing = [s for s in required if s.casefold() not in own]
    total = len(required) + 0.5 * len(preferred)
    all_matched = list(dict.fromkeys([*matched, *liked, *bonus]))
    if total < 2 or not person.skills:
        reason = "Add skills to your profile." if not person.skills else "No clear list of skills."
        return None, reason, all_matched, missing
    share = (len(matched) + 0.5 * len(liked)) / total
    # Postings list more than anyone has, so four fifths counts as everything.
    counts = []
    if required:
        counts.append(f"{len(matched)} of {len(required)} skills asked for")
    if preferred:
        counts.append(f"{len(liked)} of {len(preferred)} skills that are nice to have")
    text = f"You have {' and '.join(counts)}."
    return min(100, share / 0.8 * 100), text, all_matched, missing


def _years(value: float) -> str:
    number = f"{value:g}"
    return f"{number} {'year' if number == '1' else 'years'}"


def _experience(need: Requirements, person: Person, similar: Similarity):
    work = None if similar.work is None else _scale(similar.work, 0.2, 0.65)
    closeness = ""
    if work is not None:
        word = "close" if work >= 70 else "partly related" if work >= 40 else "not close"
        closeness = f" Your past work is {word} to what the job describes."
    if person.years is None:
        if work is None:
            return None, "Add your work experience, with dates, to your profile."
        return work, f"Your years of experience are not known.{closeness}"
    if need.min_years is None:
        if work is None:
            return None, "The posting does not say how much experience it needs."
        return work, f"The posting does not ask for a number of years.{closeness}"
    years = min(100.0, person.years / need.min_years * 100)
    text = f"Asks for {_years(need.min_years)}, and you have {_years(person.years)}.{closeness}"
    return years if work is None else 0.6 * years + 0.4 * work, text


def _education(need: Requirements, person: Person):
    if need.education_level is None:
        return None, "The posting does not ask for a degree."
    wanted = EDUCATION[need.education_level]
    if person.education_level is None:
        return None, f"Asks for {wanted}. Add your education to your profile to compare it."
    if person.education_level >= need.education_level:
        return 100, f"Asks for {wanted}, which your education meets."
    if need.education_flexible:
        return 70, f"Prefers {wanted}, but seems to accept something else."
    return 25, f"Asks for {wanted}, which is more than your profile shows."


def _role(job: Job, person: Person, similar: Similarity):
    wanted = [(r, 1.0) for r in person.preferences.target_roles]
    wanted += [(t, 0.85) for t in person.titles]
    if not wanted:
        return None, "Choose target roles in your preferences."
    padded = title_key(job.title)
    best, name = 0.0, wanted[0][0]
    for role, factor in wanted:
        words = role_words(role)
        share = sum(f" {w} " in padded for w in words) / len(words)
        # Words between the words of a role often make it another job: "product marketing manager"
        value = 100.0 if f" {' '.join(words)} " in padded else 80 * share if share == 1 else 0
        value = value or 50 * share
        if value * factor > best:
            best, name = value * factor, role
    if similar.role is not None and (meaning := _scale(similar.role, 0.3, 0.75)) > best:
        best, name = meaning, similar.role_name or name
    word = "matches" if best >= 80 else "is related to" if best >= 45 else "is not close to"
    return (
        best,
        f"The title {word} {name}." if best >= 45 else "The title is not close to your roles.",
    )


def _location(job: Job, person: Person, eligibility: Eligibility, sponsorship: Sponsorship):
    prefs = person.preferences
    home = person.document.work_authorization.country_of_residence
    wanted = set(prefs.target_countries) or ({home} if home else set())
    place: float | None = None
    text = "Choose target countries in your preferences."
    if wanted:
        if not job.countries:
            place, text = 50, "The country is not clear from the posting."
        elif hits := [c for c in job.countries if c in wanted]:
            place, text = 100, f"In {country_names(hits)}, which you chose."
        else:
            place, text = (
                10,
                f"In {country_names(job.countries)}, which is not among your countries.",
            )
        if place == 100 and prefs.target_cities and job.workplace != "remote":
            where = " ".join(job.locations).casefold()
            if not any(city.casefold() in where for city in prefs.target_cities):
                place, text = 75, f"{text} It is not in one of your cities."
    if prefs.work_modes and job.workplace and job.workplace not in prefs.work_modes:
        place = min(100 if place is None else place, 40)
        text += f" The workplace ({job.workplace}) is not one you chose."
    access = {
        "eligible": 100,
        "needs_sponsorship": 90 if sponsorship == "confirmed" else 65,
        "not_eligible": 0,
    }.get(eligibility)
    known = [v for v in (place, access) if v is not None]
    return (sum(known) / len(known) if known else None), text


def _seniority(job: Job, need: Requirements, person: Person):
    prefs = person.preferences
    values, notes = [], []
    own = prefs.experience_level
    if own and need.level:
        gap = abs(LEVELS.index(own) - LEVELS.index(need.level))
        values.append([100, 60, 20, 0, 0, 0][gap])
        notes.append(
            f"The job is {LEVEL_NAMES[need.level]}, "
            + ("as you want." if gap == 0 else f"and you look for {LEVEL_NAMES[own]}.")
        )
    if prefs.employment_types and job.employment:
        fits = job.employment in prefs.employment_types
        values.append(100 if fits else 20)
        if not fits:
            notes.append(f"It is {job.employment.replace('_', ' ')}, which you did not choose.")
    comparable = (
        prefs.min_salary
        and job.salary_max
        and job.salary_currency == prefs.salary_currency
        and job.salary_period == prefs.salary_period
    )
    if comparable:
        fits = job.salary_max >= prefs.min_salary
        values.append(100 if fits else 20)
        notes.append("The salary reaches your minimum." if fits else "It pays below your minimum.")
    if not values:
        return None, "Not stated." if own else "Choose an experience level in your preferences."
    return sum(values) / len(values), " ".join(notes) or "The terms are what you want."


def judge_eligibility(
    job: Job, need: Requirements, person: Person, registered: set[str]
) -> tuple[Eligibility, str, Sponsorship, list[Country]]:
    """May this person take the job? Decided by rules from the posting, never by a model."""
    work = person.document.work_authorization
    nationality = person.document.personal.nationality
    allowed = set(work.authorized_countries)
    if not allowed and work.requires_sponsorship == "no" and work.country_of_residence:
        allowed = {work.country_of_residence}
    countries = []
    for code in job.countries or [None]:
        sponsorship, reason = classify(need.statements, code, code in registered)
        countries.append(
            Country(
                country=code, sponsorship=sponsorship, reason=reason, authorized=code in allowed
            )
        )
    wanted = [c for c in countries if c.country in person.preferences.target_countries]
    relevant = wanted or countries
    best = min(relevant, key=lambda c: ORDER.index(c.sponsorship))
    answer = lambda e, why: (e, why, best.sponsorship, countries)  # noqa: E731

    for s in need.statements:
        if s.signal == "requires_citizenship":
            if s.country and nationality == s.country:
                continue
            if s.country and nationality:
                return answer(
                    "not_eligible",
                    f"The posting asks for {country_names([s.country])} citizenship.",
                )
            return answer(
                "needs_verification", f"The posting asks for a certain citizenship: “{s.quote}”"
            )
    if any(s.signal == "requires_clearance" for s in need.statements):
        return answer("needs_verification", "The posting asks for a security clearance.")
    if not job.countries:
        return answer("needs_verification", "The country is not clear from the posting.")
    if not allowed and work.requires_sponsorship is None:
        return answer("needs_verification", "Say in your profile where you are allowed to work.")
    open_to = [c.country for c in relevant if c.authorized]
    if open_to:
        return answer("eligible", f"You are allowed to work in {country_names(open_to)}.")
    if best.sponsorship == "confirmed":
        return answer("needs_sponsorship", f"You need a visa. {best.reason}")
    if best.sponsorship == "unavailable":
        return answer("not_eligible", f"You would need a visa. {best.reason}")
    return answer("needs_verification", f"You need a visa. {best.reason} Ask before you apply.")


def score_job(
    job: Job,
    need: Requirements,
    person: Person,
    registered: set[str],
    similar: Similarity,
    confirmed_skills: list[str] = (),  # type: ignore[assignment]
) -> Result:
    eligibility, why, sponsorship, countries = judge_eligibility(job, need, person, registered)
    extra = {canonical(s).casefold() for s in confirmed_skills}
    skill_score, skill_text, matched, missing = _skills(job, need, person, extra)
    found: dict[Criterion, tuple[float | None, str]] = {
        "skills": (skill_score, skill_text),
        "experience": _experience(need, person, similar),
        "education": _education(need, person),
        "role": _role(job, person, similar),
        "location": _location(job, person, eligibility, sponsorship),
        "seniority": _seniority(job, need, person),
    }
    weights = person.weights.model_dump()
    parts = [
        Part(
            criterion=name,
            weight=weights[name],
            score=None if value is None else round(value),
            text=text,
        )
        for name, (value, text) in found.items()
    ]
    known = [(p.weight, p.score) for p in parts if p.score is not None]
    known_weight = sum(w for w, _ in known)
    # Suitability has to rest on the work itself, not only on place and terms.
    has_substance = found["skills"][0] is not None or found["experience"][0] is not None
    total = None
    if known_weight >= MINIMUM_KNOWN and has_substance:
        total = round(sum(w * s for w, s in known) / known_weight)
    return Result(
        score=total,
        known_weight=known_weight,
        parts=parts,
        skills_matched=matched,
        skills_missing=missing,
        eligibility=eligibility,
        eligibility_reason=why,
        sponsorship=sponsorship,
        countries=countries,
    )
