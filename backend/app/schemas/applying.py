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
    has_next: bool = False


class Form(Strict):
    pages: list[FormPage] = []
    # The site checks for automated visitors, so the user presses the last button.
    protected: bool = False

    def fields(self) -> list[FormField]:
        return [f for page in self.pages for f in page.fields]


class StoredFile(Strict):
    key: str
    name: str
    type: str
    sha256: str


class Answer(Strict):
    value: Value = None
    source: Literal["profile", "preferences", "resume", "bank", "draft", "you"] | None = None
    # Prepared, but not certain. The user has to look at it before it can be used.
    check: bool = False
    note: str | None = None
    file: StoredFile | None = None

    def empty(self) -> bool:
        return self.file is None and self.value in (None, "", [], False)


class JobSnapshot(Strict):
    title: str
    company: str
    locations: list[str]
    description: str | None
    url: str
    score: int | None
    eligibility: str | None
    sponsorship: str | None


class ResumeUsed(Strict):
    resume_id: uuid.UUID | None
    title: str
    version_no: int
    filename: str


class Confirmation(Strict):
    text: str | None = None
    url: str | None = None
    reference: str | None = None


ApplicationStatus = Literal[
    "preparing",
    "needs_info",
    "ready",
    "submitting",
    "needs_you",
    "unclear",
    "submitted",
    "failed",
    "cancelled",
]


class AnswerOut(Strict):
    value: Value
    source: str | None
    check: bool
    note: str | None
    filename: str | None


class QuestionOut(Strict):
    field: FormField
    answer: AnswerOut
    missing: bool
    can_save: bool = Field(description="Whether the answer may go to the answer bank")


class PageOut(Strict):
    questions: list[QuestionOut]


class ApplicationSummary(Strict):
    id: uuid.UUID
    job_id: uuid.UUID | None
    title: str
    company: str
    locations: list[str]
    status: ApplicationStatus
    message: str | None
    missing: int
    submitted_at: datetime | None
    confirmed_by: Literal["website", "user"] | None
    updated_at: datetime


class ApplicationOut(ApplicationSummary):
    revision: int
    # Stands for everything that is shown. An approval has to name it.
    content_hash: str
    url: str
    platform: str | None
    job: JobSnapshot
    job_closed: bool
    pages: list[PageOut]
    more_pages: bool
    protected: bool
    resume: ResumeUsed | None
    resume_approved: bool
    confirmation: Confirmation | None
    has_filled_picture: bool
    has_confirmation_picture: bool
    # For finishing the form by hand.
    details: list[tuple[str, str]]
    browser_running: bool


class AnswerIn(Strict):
    key: str
    value: Value
    save: bool = False  # to the answer bank


class AnswersIn(Strict):
    revision: int
    answers: Annotated[list[AnswerIn], Field(min_length=1, max_length=200)]


class ApproveApplication(Strict):
    content_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class OutcomeIn(Strict):
    sent: bool


class LiveEvent(Strict):
    kind: Literal["click", "text", "key", "scroll"]
    x: Annotated[float, Field(ge=0, le=1)] = 0  # share of the width
    y: Annotated[float, Field(ge=0, le=1)] = 0
    text: Annotated[str, StringConstraints(max_length=500)] = ""
    key: Literal["Enter", "Tab", "Backspace", "Escape", "ArrowUp", "ArrowDown"] | None = None
    delta: Annotated[float, Field(ge=-2000, le=2000)] = 0


class LiveEvents(Strict):
    events: Annotated[list[LiveEvent], Field(min_length=1, max_length=50)]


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
