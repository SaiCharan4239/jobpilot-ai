import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.schemas.common import Country, OptCountry, OptShort, OptText, OptUrl, Required, Strict

FieldKind = Literal[
    "text",
    "textarea",
    "email",
    "phone",
    "url",
    "number",
    "date",
    "select",  # one of the options, whatever it looks like on the page
    "multi",  # any number of the options
    "suggest",  # the page offers matches while typing, such as for a city
    "checkbox",
    "file",
]
Text = Annotated[str, StringConstraints(max_length=20_000)]
Value = Text | Annotated[list[Text], Field(max_length=100)] | bool | None


class FormField(Strict):
    key: str
    label: str
    help: str | None = None
    kind: FieldKind
    required: bool = False
    options: list[str] = []
    max_length: int | None = None
    accept: str | None = None  # for files
    topic: str | None = None  # what the question is about, if recognised
    # Questions about health, origin and the like, and consent: only the user answers these.
    personal_choice: bool = False
    # The user should explain something in their own words.
    open_question: bool = False


class FormPage(Strict):
    fields: list[FormField] = []


class Form(Strict):
    pages: list[FormPage] = []

    def fields(self) -> list[FormField]:
        return [f for page in self.pages for f in page.fields]


class StoredFile(Strict):
    key: str
    name: str
    type: str


class Answer(Strict):
    value: Value = None
    source: Literal["profile", "preferences", "resume", "bank", "draft", "rule", "you"] | None = (
        None
    )
    # Likely, but not certain. It is never sent before the user has looked at it.
    check: bool = False
    note: str | None = None
    file: StoredFile | None = None

    def empty(self) -> bool:
        return self.file is None and self.value in (None, "", [], False)


class Check(Strict):
    """Something the agent made sure of before it sent an application."""

    label: str
    ok: bool
    detail: str | None = None


class JobSnapshot(Strict):
    """The job as it was when the user applied."""

    title: str
    company: str
    locations: list[str]
    countries: list[str]
    description: str | None
    url: str
    score: int | None
    eligibility: str | None
    sponsorship: str | None


class ResumeUsed(Strict):
    resume_id: uuid.UUID | None
    title: str
    version_no: int
    tailored: bool


class Confirmation(Strict):
    text: str | None = None
    url: str | None = None
    reference: str | None = None


ApplicationStatus = Literal[
    "queued",  # waiting for its turn
    "running",
    "needs_info",  # the user has to answer questions
    "needs_you",  # the website checks for a person, and its page is open for the user
    "by_hand",  # the agent cannot apply there
    "unclear",  # sent, but the website did not say what became of it
    "submitted",
    "failed",
    "cancelled",
]


Stage = Literal["applied", "assessment", "interview", "offer", "rejected", "withdrawn"]
InterviewKind = Literal["phone", "video", "onsite", "assessment", "other"]


class QuestionOut(Strict):
    field: FormField
    value: Value
    source: str | None
    note: str | None
    filename: str | None
    # The user has to answer this, or look at the answer, before the agent can go on.
    open: bool
    can_save: bool = Field(description="Whether the answer may go to the answer bank")


class ApplicationSummary(Strict):
    id: uuid.UUID
    job_id: uuid.UUID | None
    title: str
    company: str
    locations: list[str]
    status: ApplicationStatus
    stage: Stage | None  # once it was sent
    manual: bool  # entered by the user, not sent by JobPilot
    automatic: bool
    message: str | None
    open_questions: int
    submitted_at: datetime | None
    confirmed_by: Literal["website", "user"] | None
    updated_at: datetime


class EventOut(Strict):
    id: uuid.UUID
    kind: str
    by: Literal["agent", "user"]
    at: datetime
    happened_on: date | None
    note: str | None


class InterviewIn(Strict):
    kind: InterviewKind
    starts_at: AwareDatetime  # for an assessment, when it is due
    minutes: Annotated[int, Field(ge=5, le=1440)] | None = None
    place: OptText = None  # an address, a link or a phone number
    people: OptText = None
    notes: OptText = None


class InterviewOut(Strict):
    id: uuid.UUID
    kind: InterviewKind
    starts_at: datetime
    minutes: int | None
    place: str | None
    people: str | None
    notes: str | None


class ApplicationOut(ApplicationSummary):
    url: str
    platform: str | None
    job: JobSnapshot
    job_closed: bool
    questions: list[QuestionOut]
    checks: list[Check]
    resume: ResumeUsed | None
    resume_filename: str | None
    confirmation: Confirmation | None
    has_filled_picture: bool
    has_confirmation_picture: bool
    notes: str | None
    follow_up_on: date | None
    follow_up_note: str | None
    history: list[EventOut]
    interviews: list[InterviewOut]
    # The page that is open waits for a code that the company sent to the user.
    wants_code: bool
    # For applying by hand: label and value.
    details: list[tuple[str, str]]


class AnswerIn(Strict):
    key: Annotated[str, StringConstraints(max_length=40)]
    value: Value
    save: bool = False  # to the answer bank


class AnswersIn(Strict):
    answers: Annotated[list[AnswerIn], Field(min_length=1, max_length=200)]


class OutcomeIn(Strict):
    sent: bool


class ManualIn(Strict):
    """An application that JobPilot did not send."""

    title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    company: Required
    location: OptShort = None
    countries: Annotated[list[Country], Field(max_length=20)] = []
    url: OptUrl = None
    applied_on: date
    stage: Stage = "applied"
    reference: OptShort = None
    notes: OptText = None


class AppliedIn(Strict):
    """The user applied for a job of JobPilot by themselves."""

    applied_on: date


class StageIn(Strict):
    stage: Stage
    happened_on: date | None = None
    note: OptText = None


class TrackingIn(Strict):
    """Only what is named is changed."""

    notes: OptText = None
    reference: OptShort = None
    follow_up_on: date | None = None
    follow_up_note: OptText = None


State = Literal[
    "shortlisted",
    "resume_pending",
    "resume_approved",
    "in_progress",
    "needs_you",
    "cancelled",
    "applied",
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
]


class TrackerFilters(Strict):
    q: Annotated[str, StringConstraints(max_length=200)] = ""
    state: Annotated[list[State], Field(max_length=12)] = []
    country: Annotated[list[Country], Field(max_length=50)] = []
    sort: Literal["attention", "newest", "applied", "company", "title"] = "attention"
    page: Annotated[int, Field(ge=1, le=10_000)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 25


class TrackerRow(Strict):
    application_id: uuid.UUID | None  # none yet for a job that is only on the shortlist
    job_id: uuid.UUID | None
    title: str
    company: str
    countries: list[str]
    state: State
    status: ApplicationStatus | None
    message: str | None
    automatic: bool
    manual: bool
    submitted_at: datetime | None
    updated_at: datetime
    next_interview_at: datetime | None
    follow_up_on: date | None


class TrackerPage(Strict):
    items: list[TrackerRow]
    total: int
    counts: dict[str, int]  # of all rows, by state
    countries: list[str]


class UpcomingItem(Strict):
    application_id: uuid.UUID
    title: str
    company: str
    kind: InterviewKind | Literal["follow_up"]
    starts_at: datetime | None
    on: date | None
    note: str | None


class LiveEvent(Strict):
    kind: Literal["click", "text", "key", "scroll", "code"]
    x: Annotated[float, Field(ge=0, le=1)] = 0  # share of the width
    y: Annotated[float, Field(ge=0, le=1)] = 0
    text: Annotated[str, StringConstraints(max_length=500, strip_whitespace=False)] = ""
    key: Literal["Enter", "Tab", "Backspace", "Escape", "ArrowUp", "ArrowDown"] | None = None
    delta: Annotated[float, Field(ge=-2000, le=2000)] = 0


class LiveEvents(Strict):
    events: Annotated[list[LiveEvent], Field(min_length=1, max_length=50)]


class ApplySettingsIn(Strict):
    automatic: bool
    min_score: Annotated[int, Field(ge=0, le=100)]
    daily_limit: Annotated[int, Field(ge=1, le=200)]
    company_limit: Annotated[int, Field(ge=1, le=50)]
    visa_rule: Literal["confirmed", "likely", "any"]
    tailor: bool
    accept_statements: bool
    decline_personal: bool


class ApplySettingsOut(ApplySettingsIn):
    sent_today: int
    worker_running: bool


class AutomaticOut(Strict):
    """Whether automatic applying takes a job, and every reason why it does not."""

    # off: not switched on; blocked: something about the account; done: there is an application
    state: Literal["off", "blocked", "done", "skipped", "waiting", "next"]
    reasons: list[str] = []
    visa: bool = False  # another choice for visas would let it through that check


Permission = Literal["free", "sponsor"]


class CountrySetup(Strict):
    country: Country
    # Free: works there without sponsorship, now and later.
    permission: Permission | None = None
    salary: OptShort = None


class ApplySetup(Strict):
    """What most forms ask for, on one page."""

    first_name: OptShort = None
    last_name: OptShort = None
    phone: OptShort = None
    location: OptShort = None
    country_of_residence: OptCountry = None
    linkedin_url: OptUrl = None
    relocation: bool | None = None
    notice_period: OptShort = None
    start_date: OptShort = None
    how_heard: OptShort = None
    countries: Annotated[list[CountrySetup], Field(max_length=100)] = []


class ApplySetupOut(ApplySetup):
    missing: int = Field(description="How many of these are still open")


class SavedAnswerIn(Strict):
    question: Annotated[str, StringConstraints(min_length=3, max_length=500)]
    value: Annotated[str, StringConstraints(min_length=1, max_length=5000)]
    countries: Annotated[list[Required], Field(max_length=20)] = []


class SavedAnswerOut(Strict):
    id: uuid.UUID
    question: str
    topic: str | None
    countries: list[str]
    value: str | list[str]
    updated_at: datetime
    last_used_at: datetime | None


class KnownDetail(Strict):
    """Something the profile or the preferences already answer."""

    label: str
    value: str | None
    page: Literal["profile", "preferences"]


class AnswerBank(Strict):
    known: list[KnownDetail]
    saved: list[SavedAnswerOut]
    suggested: list[str]  # common questions without an answer
