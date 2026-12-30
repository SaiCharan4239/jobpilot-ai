"""Apply for one job: choose the resume, answer the form, check everything, send, and see what
the website says.

No approval is asked for. What keeps this safe is that the agent stops and asks whenever an answer
is missing or uncertain, that it compares the page with what it wanted to enter, and that the
button is pressed at most once: that it will be pressed is stored before it is pressed.
Everything on the page comes from a stranger. It is only compared and shown, never obeyed.
"""

import logging
import re
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.browser.page import BrowserError, open_page, settle, visit
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import (
    Application,
    ApplicationAttempt,
    ApplicationEvent,
    ApplySettings,
    Job,
    JobAnalysis,
    SavedAnswer,
    User,
)
from app.schemas.applying import Answer, Check, Form, FormField, FormPage, StoredFile
from app.services import audit
from app.services.applying import form as forms
from app.services.applying import live
from app.services.applying.answers import Known
from app.services.applying.decide import answer_all, is_open, page_shows, same_person
from app.services.applying.form import Confirmed, PageForm
from app.services.applying.resume import Chosen, choose
from app.services.applying.states import LEASE, WORKING, move
from app.services.matching.analyze import Requirements, analyze, source_hash
from app.services.matching.person import Person
from app.services.matching.service import load_person
from app.services.storage import get_store

log = logging.getLogger(__name__)
MAX_PAGES = 12
MOST_WAITING = 4  # pages that are open for a person, of all users
ANSWER_SECONDS = 45  # how long a website may take to answer after the button
APPLIED_AGAIN_AFTER = timedelta(days=180)


class Stop(Exception):
    """The agent cannot go on. The message is for the user."""

    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Gone(Exception):
    """The user cancelled, or another worker has taken over."""


@dataclass
class Work:
    id: uuid.UUID
    attempt_id: uuid.UUID
    user_id: uuid.UUID
    url: str
    job: Job
    person: Person
    known: Known
    settings: ApplySettings
    skills: list[str]
    given: dict[str, Answer]
    resume: Chosen
    pages: list[FormPage] = field(default_factory=list)
    answers: dict[str, Answer] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    renewed: float = 0
    sent: bool = False
    company: str = "The company"
    alone: bool = False  # the agent started this run by itself
    code_until: float = 0  # the website has a code of the user, and may still be looking at it
    pictures: dict[str, str] = field(default_factory=dict)

    def check(self, label: str, ok: bool, detail: str | None = None) -> None:
        self.checks.append(Check(label=label, ok=ok, detail=detail))

    def alive(self, force: bool = False) -> None:
        """Keep the lease, and notice when the user cancels."""
        if not force and time.monotonic() - self.renewed < 5:
            return
        self.renewed = time.monotonic()
        with SessionLocal() as db:
            mine = db.execute(
                update(Application)
                .where(Application.id == self.id, Application.status.in_(WORKING))
                .values(lease_until=datetime.now(UTC) + LEASE, updated_at=Application.updated_at)
                .returning(Application.id)
            ).first()
            db.commit()
        if mine is None:
            raise Gone


# Before the browser opens --------------------------------------------------------------------


def _twin(db: Session, app: Application, job: Job) -> Application | None:
    """The same job, sent before under another posting."""
    return db.scalar(
        select(Application)
        .outerjoin(Job, Job.id == Application.job_id)
        .where(
            Application.user_id == app.user_id,
            Application.id != app.id,
            Application.status.in_(("submitted", "unclear")),
            Application.requested_at > datetime.now(UTC) - APPLIED_AGAIN_AFTER,
            or_(
                and_(
                    Job.company_id == job.company_id,
                    Job.title_key == job.title_key,
                    Job.locations == job.locations,
                ),
                # What the user has entered has only names.
                and_(
                    Application.job_id.is_(None),
                    func.lower(Application.company) == app.company.lower(),
                    func.lower(Application.title) == job.title.lower(),
                ),
            ),
        )
    )


def _begin(application_id: uuid.UUID) -> Work:
    with SessionLocal() as db:
        app = db.get(Application, application_id)
        if app is None or app.status != "running":
            raise Gone
        job = db.get(Job, app.job_id) if app.job_id else None
        if job is None:
            raise Stop("failed", "This job is no longer in JobPilot.")
        if job.closed_at:
            raise Stop("failed", "The company took this job down, so nothing was sent.")
        if _twin(db, app, job):
            raise Stop(
                "failed", "You already applied for the same job at this company. Nothing was sent."
            )
        user = db.get_one(User, app.user_id)
        person = load_person(db, user.id)
        settings = db.scalar(select(ApplySettings).where(ApplySettings.user_id == user.id))
        settings = settings or ApplySettings(
            tailor=True, accept_statements=False, decline_personal=True
        )
        analysis = db.scalar(select(JobAnalysis).where(JobAnalysis.job_id == job.id))
        known = analysis is not None and analysis.source_hash == source_hash(job)
        need = Requirements.model_validate(analysis.requirements) if known else analyze(job)
        saved = list(db.scalars(select(SavedAnswer).where(SavedAnswer.user_id == user.id)))
        given = {k: Answer.model_validate(v) for k, v in (app.answers or {}).items()}
        # A written answer that passed its checks is kept, unless the profile has changed since.
        same_profile = app.profile_version_no == person.version_no
        given = {
            k: a
            for k, a in given.items()
            if a.source == "you" or (a.source == "draft" and not a.check and same_profile)
        }
        attempt = ApplicationAttempt(id=uuid.uuid4(), user_id=user.id, application_id=app.id)
        db.add(attempt)
        app.profile_version_no = person.version_no
        user_id, url, company = app.user_id, app.url, app.company
        started_by = db.scalar(
            select(ApplicationEvent.by)
            .where(ApplicationEvent.application_id == app.id, ApplicationEvent.kind == "queued")
            .order_by(ApplicationEvent.created_at.desc())
            .limit(1)
        )
        db.commit()
        db.expunge_all()
    # The resume may be written by Claude, so no database connection is held here.
    resume = choose(user_id, job.id, settings.tailor)
    if isinstance(resume, str):
        raise Stop("needs_info", resume)
    return Work(
        id=application_id,
        attempt_id=attempt.id,
        user_id=user_id,
        url=url,
        job=job,
        person=person,
        known=Known(
            email=user.email,
            profile=person.document,
            preferences=person.preferences,
            job_countries=job.countries,
            saved=saved,
        ),
        settings=settings,
        skills=[*need.required_skills, *need.preferred_skills],
        given=given,
        resume=resume,
        company=company,
        alone=started_by == "agent",
    )


def _check_person(work: Work) -> None:
    name, content = work.person.document.personal.full_name, work.resume.content
    if not name:
        raise Stop("needs_info", "Your profile has no name yet. Add it, then continue.")
    if content and not same_person(name, content.full_name):
        raise Stop(
            "needs_info",
            f"Your profile says {name}, but the resume belongs to {content.full_name}. "
            "Correct one of them, then continue.",
        )
    detail = f"{work.resume.title}, version {work.resume.version_no}"
    work.check("The resume is yours and fits your profile", True, detail)


# The form ------------------------------------------------------------------------------------


def _answers_for(work: Work, fields: list[FormField]) -> None:
    fresh = [f for f in fields if f.key not in work.answers]
    work.answers |= answer_all(
        fresh, work.given, work.known, work.settings, work.job, work.person, work.skills
    )
    for f in fresh:
        if f.kind != "file" or f.topic != "resume":
            continue
        document = work.resume.document(f.accept)
        if document:
            stored = StoredFile(key="", name=document.name, type=document.type)
            work.answers[f.key] = Answer(source="resume", file=stored)
            work.files[f.key] = document.data
    if missing := next(
        (f for f in fresh if f.kind == "file" and is_open(f, work.answers[f.key])), None
    ):
        raise Stop(
            "by_hand",
            f"This form asks for a file that JobPilot does not have: “{missing.label[:120]}”.",
        )


def _ask_if_needed(work: Work) -> None:
    fields = [f for page in work.pages for f in page.fields]
    open_ = sum(is_open(f, work.answers.get(f.key)) for f in fields)
    if open_:
        n = "One question needs" if open_ == 1 else f"{open_} questions need"
        raise Stop("needs_info", f"{n} your answer. JobPilot sends the application after that.")


def _doubt(work: Work, problems: dict[str, str]) -> None:
    """Give answers that the website did not take back to the user."""
    for key, reason in problems.items():
        if key in work.answers:
            work.answers[key] = work.answers[key].model_copy(update={"check": True, "note": reason})
    for page in work.pages:
        for f in page.fields:
            f.required = f.required or f.key in problems


def _complete_page(work: Work, page: Page, form: PageForm) -> PageForm:
    """Answer and fill in one page, including questions that appear because of an answer."""
    current = FormPage(fields=form.fields())
    work.pages.append(current)
    for _ in range(4):
        work.alive()
        _answers_for(work, current.fields)
        _ask_if_needed(work)
        filled = forms.fill(page, current.fields, work.answers, work.files)
        if filled.problems:
            files = [
                f.label for f in current.fields if f.key in filled.problems and f.kind == "file"
            ]
            if files:
                raise Stop("by_hand", "The website did not take your resume file.")
            _doubt(work, filled.problems)
            _ask_if_needed(work)
        if not filled.new:
            return filled.form
        # Read again, as lists of choices are only known after opening them.
        again = forms.read(page)
        by_key = {f.key: f for f in again.fields()} if again else {}
        have = {f.key for f in current.fields}
        added = [by_key.get(f.key, f) for f in filled.new if f.key not in have]
        if not added:
            break
        current.fields += added
    raise Stop("by_hand", "The form keeps asking new questions, so JobPilot cannot complete it.")


def _text_of(page: Page) -> str:
    try:
        return f"{page.title()}\n{forms._texts(page)}"
    except PlaywrightError:
        return ""


def _signature(page: Page) -> tuple:
    form = forms.look(page)
    return (page.url, tuple(c.field.key for c in form.controls) if form else ())


def _next_page(work: Work, page: Page, form: PageForm) -> PageForm:
    before = _signature(page)
    form.at(form.next).click()
    until = time.monotonic() + 20
    while time.monotonic() < until:
        work.alive()
        page.wait_for_timeout(500)
        now = forms.look(page)
        if now and _wants_person(work, now):
            _person_needed(work, page)
        if now and _signature(page) != before:
            settle(page)
            return forms.read(page) or now
    now = forms.look(page)
    _refused(work, now, set(form.alerts))
    raise Stop("by_hand", "The form did not go on to its next page.")


def _apply(work: Work) -> Confirmed:
    _check_person(work)
    with open_page(reading=False) as page:
        visit(page, work.url)
        work.alive(force=True)
        work.check("The job is still open", True)
        posting = _text_of(page)
        form = forms.find(page)
        if not page_shows(work.job.title, f"{posting}\n{_text_of(page)}"):
            raise Stop(
                "by_hand",
                f"The page does not mention “{work.job.title[:120]}”, so JobPilot did not apply.",
            )
        work.check("The form belongs to this job", True, work.job.title)
        work.check("You have not applied for it before", True)
        form = forms.read(page) or form
        for _ in range(MAX_PAGES):
            form = _complete_page(work, page, form)
            if _wants_person(work, form):
                _person_needed(work, page)
            if form.submit is not None:
                break
            if form.next is None:
                raise Stop("by_hand", "JobPilot could not find the button that sends this form.")
            form = _next_page(work, page, form)
        else:
            raise Stop("by_hand", "This form has too many pages.")
        return _send(work, page)


# Sending -------------------------------------------------------------------------------------


def _picture(work: Work, page: Page, name: str) -> None:
    try:
        data = page.screenshot(full_page=True, type="jpeg", quality=60, timeout=15_000)
        work.pictures[name] = get_store().save(work.user_id, data)
    except (PlaywrightError, OSError):
        log.warning("No picture of application %s could be kept", work.id)


def _final_checks(work: Work, form: PageForm) -> None:
    fields = [f for page in work.pages for f in page.fields]
    answered = [f for f in fields if not work.answers[f.key].empty()]
    _ask_if_needed(work)
    work.check(
        "Every required question has a certain answer",
        True,
        f"{len(answered)} answers, from your profile, your answers and your settings",
    )
    has_file = any(work.answers[f.key].file for f in fields)
    work.check(
        "Your resume is attached" if has_file else "The form does not ask for a resume", True
    )
    work.check("The page shows exactly these answers", True)
    if any(work.answers[f.key].source == "draft" for f in answered):
        work.check("Written answers were compared with your profile a second time", True)


def _send(work: Work, page: Page) -> Confirmed:
    form = forms.look(page)
    if form is None or form.submit is None:
        raise Stop("failed", "The form disappeared before it could be sent. Nothing was sent.")
    button = form.at(form.submit)
    if not button.is_enabled():
        shown = f" It says: “{form.alerts[0][:200]}”" if form.alerts else ""
        raise Stop("by_hand", f"The website does not let the form be sent.{shown}")
    _final_checks(work, form)
    _picture(work, page, "filled")
    said_before, alerts_before = forms.says_done(page), set(form.alerts)
    with SessionLocal() as db:
        app = db.get(Application, work.id, with_for_update=True)
        if app is None or app.status != "running":
            raise Gone
        attempt = db.get_one(ApplicationAttempt, work.attempt_id)
        labels = {f.key: f.label for p in work.pages for f in p.fields}
        attempt.content = {
            "url": page.url,
            "resume_version_id": str(work.resume.version_id),
            "answers": [
                {"question": labels[key], "value": a.file.name if a.file else a.value}
                for key, a in work.answers.items()
                if key in labels and not a.empty()
            ],
            "checks": [c.model_dump() for c in work.checks],
        }
        attempt.sent_at = datetime.now(UTC)
        app.lease_until = datetime.now(UTC) + LEASE
        db.commit()
    work.sent = True
    try:
        button.click()
    except PlaywrightError:
        log.info("Pressing the button of application %s reported a problem", work.id)
    done = _result(work, page, said_before, alerts_before)
    _picture(work, page, "confirmation")
    return done


def _settled(page_form: PageForm) -> bool:
    """The form is back and could be sent again, so the website is not working on it any more."""
    try:
        return page_form.submit is not None and page_form.at(page_form.submit).is_enabled()
    except PlaywrightError:
        return False


def _result(work: Work, page: Page, said_before: bool, alerts_before: set[str]) -> Confirmed:
    started = time.monotonic()
    back = 0  # how often in a row the form was seen again
    while time.monotonic() - started < ANSWER_SECONDS:
        page.wait_for_timeout(700)
        work.alive()
        if done := forms.confirmation(page, said_before):
            return done
        form = forms.look(page)
        if form and _wants_person(work, form):
            if done := _person_needed(work, page, said_before):
                return done
            continue
        back = back + 1 if form and _settled(form) else 0
        if back >= 5:
            _refused(work, form, alerts_before)
    raise Stop(
        "unclear",
        "JobPilot pressed the button, but the website did not say whether it got your application. "
        "Look for a confirmation in your email.",
    )


_BUSY = re.compile(r"submitting|sending|loading|uploading|please wait|processing", re.I)


def _refused(work: Work, form: PageForm | None, alerts_before: set[str]) -> None:
    """The website shows its form again and says what it does not like."""
    if form is None or not (form.submit or form.next):
        return
    fields = [f for p in work.pages for f in p.fields]
    names = {c.field.key: c.name for c in form.controls}
    wrong = {
        known.key: "The website did not accept this answer."
        for c in form.controls
        if c.invalid and (known := forms.match(fields, names, c))
    }
    new = [a for a in form.alerts if a not in alerts_before and not _BUSY.search(a)]
    said = f" It says: “{new[0][:250]}”" if new else ""
    if wrong:
        _doubt(work, wrong)
        n = "an answer" if len(wrong) == 1 else f"{len(wrong)} answers"
        raise Stop("needs_info", f"The website did not accept {n}, so nothing was sent.{said}")
    if new:
        raise Stop("by_hand", f"The website did not accept the application.{said}")


# When the website wants to see a person --------------------------------------------------------


def _act(page: Page, event: live.LiveEvent) -> None:
    size = page.viewport_size or {"width": 1, "height": 1}
    x, y = event.x * size["width"], event.y * size["height"]
    if event.kind == "click":
        page.mouse.click(x, y)
    elif event.kind == "text":
        page.keyboard.type(event.text)
    elif event.kind == "key" and event.key:
        page.keyboard.press(event.key)
    elif event.kind == "scroll":
        page.mouse.move(x, y)
        page.mouse.wheel(0, event.delta)


def _wants_person(work: Work, form: PageForm) -> bool:
    return form.challenge or (form.code and time.monotonic() > work.code_until)


def _room_to_wait(work: Work) -> bool:
    """Each open page takes a browser. The last places are for what the user has started."""
    with SessionLocal() as db:
        waiting = db.scalars(select(func.count()).where(Application.status == "needs_you")).one()
    return waiting < (MOST_WAITING - 2 if work.alone else MOST_WAITING)


def _not_solved(work: Work, code: bool, waited: bool) -> Stop:
    """Set the application aside, so that the agent goes on with the next one."""
    if code:
        # The website asks for the code before it takes the application.
        why = "nobody entered it in time" if waited else "other pages were waiting already"
        return Stop(
            "failed",
            f"{work.company} sent you a code by email, and {why}. The application was not "
            "completed. Press “Let JobPilot try again” when you have a minute. You may get a new "
            "code.",
        )
    if work.sent:
        return Stop(
            "unclear",
            "The website still wanted to see a person when the time was up. It did not say "
            "whether it got your application.",
        )
    why = "nobody solved it in time" if waited else "other pages were waiting already"
    return Stop(
        "failed",
        f"The website checks for a person, and {why}. Nothing was sent. Press “Let JobPilot try "
        "again” when you have a minute.",
    )


def _use_code(work: Work, page: Page, text: str) -> bool:
    """Enter the code that the user gave. Returns whether that was possible."""
    code = re.sub(r"[\s-]", "", text)
    form = forms.look(page)
    if not code or form is None or not form.code:
        return False
    forms.enter_code(page, form, code)
    work.code_until = time.monotonic() + 15
    if work.sent:  # otherwise the agent goes on with its checks, and then sends
        page.wait_for_timeout(300)
        form = forms.look(page) or form
        if form.submit is not None:
            form.at(form.submit).click()
        else:
            page.keyboard.press("Enter")
    return True


def _person_needed(work: Work, page: Page, said_before: bool = False) -> Confirmed | None:
    """Let the user solve a CAPTCHA or enter a code. JobPilot never does that itself.

    Returns the confirmation if the website sends the form afterwards, and nothing if the agent
    can go on.
    """
    form = forms.look(page)
    code = bool(form and form.code and not form.challenge)
    if not _room_to_wait(work):
        raise _not_solved(work, code, waited=False)
    minutes = get_settings().browser_wait_minutes
    if code:
        live.ask_code(work.id, 60 * minutes)
        title = f"{work.company} needs a code: {work.job.title}"
        message = (
            f"{work.company} sent a code to your email. Enter it here within {minutes} minutes, "
            "and JobPilot sends the application."
        )
    else:
        title = None
        message = (
            f"The website wants to see a person. Open the page here within {minutes} minutes and "
            "solve the check, and JobPilot goes on by itself."
        )
    _move(work, "needs_you", message, from_=("running",), title=title)
    until = time.monotonic() + 60 * minutes
    last_look = last_picture = entered = 0.0
    clear = 0
    try:
        while time.monotonic() < until:
            page.wait_for_timeout(120)
            work.alive()
            for event in live.received(work.id):
                try:
                    if event.kind != "code":
                        _act(page, event)
                    elif _use_code(work, page, event.text):
                        entered = time.monotonic()
                except PlaywrightError:
                    continue
                last_picture = 0
            if entered and not work.sent:
                _move(work, "running", None, from_=("needs_you",))
                return None
            now = time.monotonic()
            if now - last_picture > 0.6 and live.watched(work.id):
                last_picture = now
                try:
                    live.show(work.id, page.screenshot(type="jpeg", quality=55))
                except PlaywrightError:
                    continue
            if now - last_look < 1:
                continue
            last_look = now
            if work.sent and (done := forms.confirmation(page, said_before)):
                _move(work, "running", None, from_=("needs_you",))
                return done
            form = forms.look(page)
            asks = bool(form and (form.challenge or form.code))
            clear = 0 if asks else clear + 1
            if entered and asks and form and form.code and now > work.code_until:
                entered = 0
                _say(work, "The website did not accept that code. Check it and enter it again.")
            if entered and not asks and now - entered > ANSWER_SECONDS:
                break
            # After the button was pressed only the website's answer counts, or the time limit.
            if not work.sent and form and clear >= 2:
                _move(work, "running", None, from_=("needs_you",))
                return None
    finally:
        live.close(work.id)
    form = forms.look(page)
    raise _not_solved(work, bool(form and form.code and not form.challenge), waited=True)


# Results ---------------------------------------------------------------------------------------


def _say(work: Work, message: str) -> None:
    with SessionLocal() as db:
        db.execute(
            update(Application)
            .where(Application.id == work.id, Application.status == "needs_you")
            .values(message=message)
        )
        db.commit()


def _move(
    work: Work, status: str, message: str | None, from_: tuple[str, ...] = WORKING,
    title: str | None = None,
) -> None:  # fmt: skip
    with SessionLocal() as db:
        app = db.get(Application, work.id, with_for_update=True)
        if app is None or app.status not in from_:
            raise Gone
        move(db, app, status, message, title=title)
        app.lease_until = datetime.now(UTC) + LEASE
        db.commit()


def _store(work: Work, app: Application) -> list[str]:
    """Record what was filled in. Returns files that are no longer needed."""
    old: list[str] = []
    app.form = Form(pages=work.pages).model_dump(mode="json")
    answers = {k: a.model_dump(mode="json") for k, a in work.answers.items()}
    # Answers for later pages, which this run did not reach, are kept.
    kept = {k: a.model_dump(mode="json") for k, a in work.given.items() if a.source == "you"}
    app.answers = kept | answers
    app.checks = [c.model_dump() for c in work.checks]
    app.resume_version_id = work.resume.version_id
    if work.pictures:
        have = app.pictures or {}
        old += [have[name] for name in work.pictures if name in have]
        app.pictures = have | work.pictures
    if work.sent and (document := work.resume.used):
        if app.resume_file:
            old.append(app.resume_file["key"])
        key = get_store().save(work.user_id, document.data)
        app.resume_file = StoredFile(key=key, name=document.name, type=document.type).model_dump()
    return old


def _forget(keys: Iterable[str]) -> None:
    for key in keys:
        try:
            get_store().delete(key)
        except Exception:
            log.exception("The file %s is no longer needed, but is still in storage", key)


def _finish(
    application_id: uuid.UUID, work: Work | None, status: str, message: str | None,
    done: Confirmed | None = None,
) -> None:  # fmt: skip
    now = datetime.now(UTC)
    old: list[str] = []
    with SessionLocal() as db:
        app = db.get(Application, application_id, with_for_update=True)
        if app is None or app.status not in WORKING:
            _forget(work.pictures.values() if work else [])
            return
        if work:
            old = _store(work, app)
            attempt = db.get(ApplicationAttempt, work.attempt_id)
            if attempt:
                attempt.outcome = status
        if done:
            app.submitted_at, app.confirmed_by = now, "website"
            app.confirmation = {"text": done.text, "url": done.url, "reference": done.reference}
        move(db, app, status, message)
        app.lease_until = None
        if done and work:
            used = [row.id for row in work.known.used]
            db.execute(update(SavedAnswer).where(SavedAnswer.id.in_(used)).values(last_used_at=now))
            audit.record(db, "application.submitted", app.user_id, application_id=str(app.id))
        db.commit()
    _forget(old)


def run(application_id: uuid.UUID) -> None:
    """Background job. The application was claimed before, see `service.claim`."""
    work: Work | None = None
    try:
        work = _begin(application_id)
        done = _apply(work)
        _finish(application_id, work, "submitted", None, done)
    except Gone:
        log.info("Application %s was cancelled while it was worked on", application_id)
        _forget(work.pictures.values() if work else [])
    except Stop as stop:
        _finish(application_id, work, stop.status, stop.message)
    except BrowserError as exc:
        # Before the button was pressed nothing can have been sent.
        if work and work.sent:
            _finish(application_id, work, "unclear", "The page closed before it gave an answer.")
        else:
            _finish(application_id, work, "by_hand", str(exc))
    except Exception:
        log.exception("Application %s failed", application_id)
        if work and work.sent:
            message = "Something went wrong after the button was pressed. Look for a confirmation."
            _finish(application_id, work, "unclear", message)
        else:
            message = "Something went wrong, and nothing was sent. Try again."
            _finish(application_id, work, "failed", message)
