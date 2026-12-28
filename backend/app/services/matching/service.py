"""Keep analyses, visa evidence and match scores up to date."""

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai import claude as claude_api
from app.ai.embeddings import embed
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import ApiError
from app.models import (
    Company,
    Job,
    JobAnalysis,
    JobMatch,
    UserCompany,
    UserPreferences,
    UserProfile,
    VisaEvidence,
)
from app.schemas.profile import ProfileDocument
from app.services.discovery.jobs import get_job
from app.services.matching import claude
from app.services.matching.analyze import (
    Requirements,
    analyze,
    source_hash,
    text_for_similarity,
)
from app.services.matching.person import Person, describe
from app.services.matching.score import Result, Similarity, score_job
from app.services.profile import _read_preferences
from app.services.visa import registers

log = logging.getLogger(__name__)
REVIEW_LOST_AFTER = timedelta(minutes=10)
BATCH = 200


def _open_jobs(user_id: uuid.UUID):
    return (
        select(Job)
        .join(UserCompany, UserCompany.company_id == Job.company_id)
        .where(
            UserCompany.user_id == user_id,
            Job.closed_at.is_(None),
            Job.duplicate_of_id.is_(None),
        )
    )


def load_person(db: Session, user_id: uuid.UUID) -> Person:
    profile = db.scalars(select(UserProfile).where(UserProfile.user_id == user_id)).one()
    prefs = db.scalars(select(UserPreferences).where(UserPreferences.user_id == user_id)).one()
    document = ProfileDocument.model_validate(profile.document)
    return describe(document, _read_preferences(prefs), profile.version_no)


def _save_analysis(
    db: Session, job: Job, method: str, need: Requirements, vectors: tuple | None
) -> None:
    values = {
        "source_hash": source_hash(job),
        "method": method,
        "requirements": need.model_dump(mode="json"),
    }
    if vectors is not None:
        values |= {"title_embedding": vectors[0], "text_embedding": vectors[1]}
    db.execute(
        insert(JobAnalysis)
        .values(id=uuid.uuid4(), job_id=job.id, **values)
        .on_conflict_do_update(index_elements=["job_id"], set_={**values, "updated_at": func.now()})
    )
    # Evidence from the posting itself.
    db.execute(delete(VisaEvidence).where(VisaEvidence.job_id == job.id))
    db.add_all(
        VisaEvidence(
            company_id=job.company_id,
            job_id=job.id,
            country=s.country,
            signal=s.signal,
            quote=s.quote,
            source_name="Job posting",
            source_url=job.url,
            source_date=job.posted_at.date() if job.posted_at else None,
            verified_at=job.last_verified_at,
            confidence="high" if s.signal != "may_offer" else "medium",
        )
        for s in need.statements
    )


def analyze_new_jobs(user_id: uuid.UUID) -> None:
    """Analyse postings that are new, or that changed since the last time."""
    while True:
        with SessionLocal() as db:
            rows = db.execute(
                _open_jobs(user_id)
                .add_columns(JobAnalysis.source_hash, JobAnalysis.title_embedding.is_(None))
                .outerjoin(JobAnalysis, JobAnalysis.job_id == Job.id)
                .order_by(Job.id)
            ).all()
            due = [job for job, known, _ in rows if known != source_hash(job)][:BATCH]
            if not due:
                return
            needs = [analyze(job) for job in due]
            titles = embed([job.title for job in due])
            texts = embed([text_for_similarity(j, n) for j, n in zip(due, needs, strict=True)])
            for i, (job, need) in enumerate(zip(due, needs, strict=True)):
                vectors = None if titles is None or texts is None else (titles[i], texts[i])
                _save_analysis(db, job, "rules", need, vectors)
            db.commit()


def update_company_evidence(user_id: uuid.UUID) -> None:
    """Look up followed companies in the sponsor registers."""
    with SessionLocal() as db:
        companies = db.scalars(
            select(Company)
            .join(UserCompany, UserCompany.company_id == Company.id)
            .where(UserCompany.user_id == user_id)
        )
        for company in companies.all():
            db.execute(
                delete(VisaEvidence).where(
                    VisaEvidence.company_id == company.id, VisaEvidence.job_id.is_(None)
                )
            )
            for found in registers.look_up(db, company.name):
                source = registers.SOURCES[found.country]
                db.add(
                    VisaEvidence(
                        company_id=company.id,
                        country=found.country,
                        signal="registered_sponsor" if found.exact else "similar_name",
                        quote="; ".join(found.names),
                        source_name=source.name,
                        source_url=source.url,
                        source_date=found.published_on,
                        confidence="medium" if found.exact else "low",
                    )
                )
        db.commit()


def _registered(db: Session, company_ids: set[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = {}
    for company_id, country in db.execute(
        select(VisaEvidence.company_id, VisaEvidence.country).where(
            VisaEvidence.company_id.in_(company_ids),
            VisaEvidence.job_id.is_(None),
            VisaEvidence.signal == "registered_sponsor",
        )
    ):
        out.setdefault(company_id, set()).add(country)
    return out


def _similarities(person: Person, analyses: list[JobAnalysis]) -> list[Similarity]:
    roles = [*person.preferences.target_roles, *person.titles]
    ready = [i for i, a in enumerate(analyses) if a.title_embedding is not None]
    out = [Similarity() for _ in analyses]
    if not ready or (vectors := embed([*roles, person.summary])) is None:
        return out
    if roles:
        titles = np.array([analyses[i].title_embedding for i in ready])
        by_role = titles @ vectors[:-1].T
        for i, row in zip(ready, by_role, strict=True):
            out[i].role, out[i].role_name = float(row.max()), roles[int(row.argmax())]
    if person.document.experience or person.skills:
        texts = np.array([analyses[i].text_embedding for i in ready])
        for i, value in zip(ready, texts @ vectors[-1], strict=True):
            out[i].work = float(value)
    return out


def _current_review(match: JobMatch | None, person: Person, analysis: JobAnalysis) -> list[str]:
    """Requirements that Claude found evidence for, while profile and posting are unchanged."""
    review = match.review if match else None
    if not review or review["profile_version_no"] != person.version_no:
        return []
    if review["source_hash"] != analysis.source_hash:
        return []
    return [m["requirement"] for m in review["matches"]]


def score_jobs(user_id: uuid.UUID, only: list[uuid.UUID] | None = None) -> None:
    with SessionLocal() as db:
        person = load_person(db, user_id)
        query = (
            _open_jobs(user_id)
            .add_columns(JobAnalysis, JobMatch)
            .join(JobAnalysis, JobAnalysis.job_id == Job.id)
            .outerjoin(JobMatch, (JobMatch.job_id == Job.id) & (JobMatch.user_id == user_id))
        )
        if only is not None:
            query = query.where(Job.id.in_(only))
        rows = db.execute(query).all()
        registered = _registered(db, {job.company_id for job, _, _ in rows})
        similar = _similarities(person, [a for _, a, _ in rows])
        values = []
        for (job, analysis, match), closeness in zip(rows, similar, strict=True):
            result = score_job(
                job,
                Requirements.model_validate(analysis.requirements),
                person,
                registered.get(job.company_id, set()),
                closeness,
                _current_review(match, person, analysis),
            )
            values.append(
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "job_id": job.id,
                    "profile_version_no": person.version_no,
                    "score": result.score,
                    "eligibility": result.eligibility,
                    "sponsorship": result.sponsorship,
                    "details": result.model_dump(mode="json"),
                }
            )
        for start in range(0, len(values), BATCH):
            statement = insert(JobMatch).values(values[start : start + BATCH])
            new = statement.excluded
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=["user_id", "job_id"],
                    set_={
                        "profile_version_no": new.profile_version_no,
                        "score": new.score,
                        "eligibility": new.eligibility,
                        "sponsorship": new.sponsorship,
                        "details": new.details,
                        "updated_at": func.now(),
                    },
                )
            )
        db.commit()


def _read_best_with_claude(user_id: uuid.UUID) -> list[uuid.UUID]:
    """Claude reads the most promising postings once. The result is shared by all users."""
    limit = get_settings().ai_jobs_per_scoring
    if not claude_api.is_configured() or limit < 1:
        return []
    with SessionLocal() as db:
        best = db.execute(
            _open_jobs(user_id)
            .add_columns(JobAnalysis.method)
            .join(JobAnalysis, JobAnalysis.job_id == Job.id)
            .join(JobMatch, (JobMatch.job_id == Job.id) & (JobMatch.user_id == user_id))
            .where(JobMatch.eligibility != "not_eligible", JobMatch.score >= 50)
            .order_by(JobMatch.score.desc(), Job.id)
            .limit(limit)
        ).all()
        jobs = [job for job, method in best if method == "rules" and job.description]
        db.expunge_all()

    def read(job: Job) -> Requirements | None:
        try:
            return claude.read_posting(job)
        except claude_api.ClaudeError as exc:
            log.warning("Claude could not read job %s: %s", job.id, exc)
            return None

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(read, jobs))
    done = []
    with SessionLocal() as db:
        for job, need in zip(jobs, results, strict=True):
            if need:
                _save_analysis(db, job, "claude", need, None)
                done.append(job.id)
        db.commit()
    return done


def refresh_matches(user_id: uuid.UUID) -> None:
    """Background job: bring all scores of a user up to date."""
    try:
        with SessionLocal() as lock_db:
            # One at a time per user. A second one waits and then sees the newest profile.
            key = user_id.int % (2**63)
            lock_db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
            registers.refresh_registers()
            analyze_new_jobs(user_id)
            update_company_evidence(user_id)
            score_jobs(user_id)
            if read := _read_best_with_claude(user_id):
                score_jobs(user_id, only=read)
    except Exception:
        log.exception("Scoring jobs for user %s failed", user_id)


def request_review(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> bool:
    """Returns whether a new review has to be made."""
    job, _, _ = get_job(db, user_id, job_id)
    if not claude_api.is_configured():
        raise ApiError(
            409, "claude_not_configured", "Detailed reviews need a Claude API key on the server."
        )
    if not job.description:
        raise ApiError(409, "no_description", "The description of this job is not known yet.")
    match = db.scalar(
        select(JobMatch)
        .where(JobMatch.user_id == user_id, JobMatch.job_id == job_id)
        .with_for_update()
    )
    if match is None:
        raise ApiError(409, "not_scored", "This job has not been compared with your profile yet.")
    now = datetime.now(UTC)
    asked = match.review_requested_at
    if match.review_status == "pending" and asked and now - asked < REVIEW_LOST_AFTER:
        db.rollback()
        return False
    match.review_status, match.review_requested_at = "pending", now
    db.commit()
    return True


def make_review(user_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Background job: compare one posting with the profile in detail."""
    review = None
    try:
        with SessionLocal() as db:
            job = db.get_one(Job, job_id)
            method = db.scalar(select(JobAnalysis.method).where(JobAnalysis.job_id == job_id))
            person = load_person(db, user_id)
            db.expunge_all()
        if method != "claude":
            need = claude.read_posting(job)
            with SessionLocal() as db:
                _save_analysis(db, job, "claude", need, None)
                db.commit()
        review = claude.compare(job, person, source_hash(job))
    except Exception as exc:
        log.warning("Review of job %s failed: %s", job_id, exc)
    with SessionLocal() as db:
        match = db.scalar(
            select(JobMatch)
            .where(JobMatch.user_id == user_id, JobMatch.job_id == job_id)
            .with_for_update()
        )
        if match:
            match.review_status = "done" if review else "failed"
            if review:
                match.review = review.model_dump(mode="json")
            db.commit()
    if review:
        score_jobs(user_id, only=[job_id])


def read_match(db: Session, user_id: uuid.UUID, job_id: uuid.UUID):
    """The match and the evidence for one job, which the caller may see."""
    match = db.scalar(
        select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id == job_id)
    )
    analysis = db.scalar(select(JobAnalysis).where(JobAnalysis.job_id == job_id))
    result = Result.model_validate(match.details) if match else None
    return match, result, analysis


def evidence_for(db: Session, company_id: uuid.UUID, job: Job | None) -> list[VisaEvidence]:
    scope = VisaEvidence.job_id.is_(None)
    if job is not None:
        scope = scope | (VisaEvidence.job_id == job.id)
    rows = db.scalars(
        select(VisaEvidence)
        .where(VisaEvidence.company_id == company_id, scope)
        .order_by(VisaEvidence.job_id.is_(None), VisaEvidence.country, VisaEvidence.signal)
    )
    return [
        e
        for e in rows
        if job is None or e.job_id or not job.countries or e.country in job.countries
    ]
