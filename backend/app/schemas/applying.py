import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.common import Required, Strict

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
    automatic: bool
    message: str | None
    open_questions: int
    submitted_at: datetime | None
    confirmed_by: Literal["website", "user"] | None
    updated_at: datetime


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


class LiveEvent(Strict):
    kind: Literal["click", "text", "key", "scroll"]
    x: Annotated[float, Field(ge=0, le=1)] = 0  # share of the width
    y: Annotated[float, Field(ge=0, le=1)] = 0
    text: Annotated[str, StringConstraints(max_length=500, strip_whitespace=False)] = ""
    key: Literal["Enter", "Tab", "Backspace", "Escape", "ArrowUp", "ArrowDown"] | None = None
    delta: Annotated[float, Field(ge=-2000, le=2000)] = 0


class LiveEvents(Strict):
    events: Annotated[list[LiveEvent], Field(min_length=1, max_length=50)]


class ApplySettingsIn(Strict):
    automatic: bool
    min_score: Annotated[int, Field(ge=50, le=100)]
    daily_limit: Annotated[int, Field(ge=1, le=50)]
    tailor: bool
    accept_statements: bool
    decline_personal: bool


class ApplySettingsOut(ApplySettingsIn):
    sent_today: int
    worker_running: bool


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
