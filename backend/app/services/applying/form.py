"""Read a form on a page, fill it in, and tell what became of it.

`reader.js` marks each control with a number. Marks are valid until the form is read again, so
every read is followed by its own fills. All texts come from the website and are only data.
"""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Locator, Page

from app.browser.page import BrowserError, follow_link, settle
from app.schemas.applying import Answer, FormField, Value
from app.services.applying.questions import classify

_READER = (Path(__file__).parent / "reader.js").read_text()
MAX_FIELDS = 150
MAX_OPTIONS = 1500
_APPLY = re.compile(
    r"^\W*(apply( now| here| online)?|apply (for|to) (this|the) (job|position|role)|"
    r"i[’']?m interested|start (your )?application|jetzt bewerben|bewerben)\W*$",
    re.I,
)
_REFUSE_COOKIES = re.compile(
    r"^\W*(reject|decline|refuse)( all)?( (optional|non-essential))?( cookies)?\W*$|"
    r"^\W*(only|use) necessary( cookies)?( only)?\W*$|^\W*alle ablehnen\W*$",
    re.I,
)
_DONE = re.compile(
    r"thank(s| you)( so much| very much)? for (applying|your application|submitting)|"
    r"(your )?application (has been |was |is )?(now )?(successfully )?(submitted|received|sent)\b|"
    r"successfully (submitted|applied|sent)|we(’|'| ha)ve received your application|"
    r"vielen dank für (ihre|deine) bewerbung|bewerbung (wurde|ist) (erfolgreich )?"
    r"(gesendet|versendet|eingegangen|übermittelt)",
    re.I,
)
_REFERENCE = re.compile(
    r"\b(?:reference|confirmation|application)\s*(?:number|no\.?|id|code|#)?\s*(?:is|:|#)\s*"
    r"#?((?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{3,39})\b",
    re.I,
)


@dataclass
class Control:
    """One field as it is on the page now."""

    field: FormField
    name: str
    widget: str
    mark: int | None
    options: list[tuple[int | None, str]]
    value: Value
    invalid: bool


@dataclass
class PageForm:
    frame: Frame
    controls: list[Control]
    next: int | None
    submit: int | None
    password: bool
    code: bool  # asks for a code that was sent to the user
    protected: bool
    challenge: bool  # a CAPTCHA is on the screen
    alerts: list[str] = field(default_factory=list)
    code_boxes: list[Locator] = field(default_factory=list)  # one, or one for each character

    def at(self, mark: int | None) -> Locator:
        return self.frame.locator(f'[data-jobpilot="{mark}"]')

    def fields(self) -> list[FormField]:
        return [c.field for c in self.controls]


def plain(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def _label(raw: dict) -> str:
    label = raw["label"]
    if raw["kind"] == "file":
        # Drop the wording of the button: "Resume/CV Attach or drag a file here".
        label = re.split(
            r"\s+(?=(?:or )?(?:attach|upload|drag|drop|choose|browse|select|accepted|no file)\b)",
            label,
            maxsplit=1,
            flags=re.I,
        )[0]
    if not label:
        words = re.sub(r"[_\-\[\]]+", " ", raw["name"]) or raw["placeholder"]
        label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", words).strip().capitalize()
    return label or "Question without a text"


def _to_controls(raw_fields: list[dict]) -> list[Control]:
    seen: Counter[str] = Counter()
    out = []
    for raw in raw_fields[:MAX_FIELDS]:
        label = _label(raw)
        identity = f"{plain(label)}|{raw['kind']}"
        seen[identity] += 1
        if seen[identity] > 1:
            identity += f"|{seen[identity]}"
        options = [o for o in raw["options"] if o["label"]][:MAX_OPTIONS]
        wanted = FormField(
            key=hashlib.sha256(identity.encode()).hexdigest()[:16],
            label=label,
            help=raw["help"] or raw["placeholder"] or None,
            kind=raw["kind"],
            required=raw["required"],
            options=list(dict.fromkeys(o["label"] for o in options)),
            max_length=raw["maxLength"],
            accept=raw.get("accept"),
        )
        out.append(
            Control(
                field=classify(wanted, raw["name"]),
                name=raw["name"],
                widget=raw["widget"],
                mark=raw.get("mark"),
                options=[(o["mark"], o["label"]) for o in options],
                value=raw["value"],
                invalid=bool(raw.get("invalid")),
            )
        )
    return out


def look(page: Page) -> PageForm | None:
    """The form as it is, without touching it. None if there is no application form."""
    best: tuple[int, Frame, dict] | None = None
    challenge = protected = password = False
    codes: list[Locator] = []
    for frame in page.frames:
        try:
            found = frame.evaluate(_READER)
        except PlaywrightError:  # the frame went away, or does not allow it
            continue
        password = password or found["password"]
        codes = codes or [frame.locator(f'[data-jobpilot="{m}"]') for m in found["codes"]]
        challenge = challenge or found["challenge"]
        protected = protected or found["protected"]
        if best is None or found["score"] > best[0]:
            best = (found["score"], frame, found)
    if best is None:
        return None
    score, frame, found = best
    if score < 5 and not (codes or challenge or password):
        return None
    return PageForm(
        frame=frame,
        controls=_to_controls(found["fields"]),
        next=found["next"],
        submit=found["submit"],
        password=password,
        code=bool(codes),
        code_boxes=codes,
        protected=protected,
        challenge=challenge,
        alerts=found["alerts"],
    )


def enter_code(page: Page, form: PageForm, code: str) -> None:
    """Type the code that the user has given, in one box or in one box for each character."""
    boxes = form.code_boxes
    if len(boxes) == len(code):
        for box, character in zip(boxes, code, strict=True):
            box.fill(character)
        return
    boxes[0].click()
    if len(boxes) == 1:
        boxes[0].fill("")
    page.keyboard.type(code, delay=30)


def _open_options(form: PageForm, control: Control) -> list[Locator]:
    """Open a list that is drawn by the page, and return its visible entries."""
    box = form.at(control.mark)
    box.scroll_into_view_if_needed()
    box.click()
    listed = box.get_attribute("aria-controls") or box.get_attribute("aria-owns")
    options = form.frame.locator("[role=option]:visible")
    if listed and form.frame.locator(f'[id="{listed}"] [role=option]:visible').count():
        options = form.frame.locator(f'[id="{listed}"] [role=option]:visible')
    try:
        options.first.wait_for(timeout=1_500)
    except PlaywrightError:
        return []
    return options.all()


def _close(form: PageForm, control: Control) -> None:
    try:
        form.at(control.mark).press("Escape", timeout=1_000)
        form.at(control.mark).evaluate("el => el.blur()")
    except PlaywrightError:
        pass


def read(page: Page) -> PageForm | None:
    """The form with the choices of every list, which some pages show only when opened."""
    form = look(page)
    if form is None:
        return None
    for control in form.controls:
        if control.widget != "combo":
            continue
        try:
            texts = [" ".join(o.inner_text().split()) for o in _open_options(form, control)]
        except PlaywrightError:
            texts = []
        _close(form, control)
        texts = [
            t for t in dict.fromkeys(texts) if t and not re.match(r"no (options|results)", t, re.I)
        ]
        if texts:
            control.field.options = texts[:MAX_OPTIONS]
        else:
            control.field.kind = "suggest"
        control.field = classify(control.field, control.name)
    return form


def refuse_cookies(page: Page) -> None:
    try:
        buttons = page.get_by_role("button", name=_REFUSE_COOKIES)
        if buttons.count() and buttons.first.is_visible():
            buttons.first.click(timeout=2_000)
    except PlaywrightError:
        pass


def find(page: Page) -> PageForm:
    """Get from the posting to its form, if it is behind an "Apply" button."""
    refuse_cookies(page)
    for step in range(3):
        form = look(page)
        if form and form.password:
            raise BrowserError(
                "This company wants you to create an account and log in, "
                "so you apply there yourself."
            )
        if form and form.controls and (form.submit or form.next):
            return form
        if form and form.challenge:
            break
        if step == 2:
            break
        for role in ("link", "button"):
            entry = page.get_by_role(role, name=_APPLY).locator("visible=true")  # type: ignore[arg-type]
            if not entry.count():
                continue
            href = entry.first.get_attribute("href")
            if href and not href.startswith(("#", "javascript:")):
                follow_link(page, href)
            else:
                entry.first.click()
                settle(page)
            break
        else:
            break
    if form and (form.challenge or form.code):
        raise BrowserError(
            "This site checks that a person opens the form, so JobPilot cannot read it."
        )
    raise BrowserError("JobPilot could not find a form that it can read on this page.")


# Filling in ------------------------------------------------------------------------------------


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _as_date(value: str, control: Control) -> str:
    """The page says how it wants dates, if it is not the international way."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return value
    if control.widget == "date":
        return value
    shape = re.sub(r"\s", "", f"{control.field.help or ''} {control.field.label}").lower()
    for pattern, style in (
        (r"mm/dd/yyyy", "%m/%d/%Y"),
        (r"dd/mm/yyyy", "%d/%m/%Y"),
        (r"dd\.mm\.yyyy", "%d.%m.%Y"),
        (r"dd-mm-yyyy", "%d-%m-%Y"),
    ):
        if re.search(pattern, shape):
            return day.strftime(style)
    return value


def same(control: Control, wanted: Answer) -> bool:
    """Whether the page now shows the answer."""
    shown, value = control.value, wanted.value
    if wanted.file:
        return wanted.file.name.casefold() in str(shown or "").casefold()
    if control.field.kind == "checkbox":
        return bool(shown) == bool(value)
    if isinstance(value, list):
        have = shown if isinstance(shown, list) else [shown]
        return {plain(str(v)) for v in value} == {plain(str(v)) for v in have if v}
    text, seen = str(value or ""), str(shown or "")
    if control.field.kind == "phone" or control.field.topic == "phone":
        a, b = _digits(text), _digits(seen)
        return bool(b) and (a.endswith(b[-7:]) if a else False)
    if control.field.kind == "date":
        return _digits(_as_date(text, control)) == _digits(seen) or _digits(text) == _digits(seen)
    if control.field.kind == "suggest":
        return bool(seen) and bool(set(plain(text).split()) & set(plain(seen).split()))
    if control.field.kind == "number":
        try:
            return float(text) == float(seen)
        except ValueError:
            return False
    return " ".join(text.split()) == " ".join(seen.split())


def _tick(form: PageForm, mark: int | None, on: bool = True) -> None:
    box = form.at(mark)
    try:
        box.set_checked(on, timeout=1_500)
    except PlaywrightError:
        # Hidden behind its label.
        if box.is_checked() != on:
            box.evaluate("el => (el.labels?.[0] || el.parentElement).click()")


def _choose(form: PageForm, control: Control, text: str) -> None:
    box = form.at(control.mark)
    options = _open_options(form, control)
    if control.field.kind == "suggest" or len(options) > 30 or not options:
        if box.evaluate("el => el.tagName") == "INPUT":
            box.fill("")
            box.press_sequentially(text, delay=15)
            form.frame.page.wait_for_timeout(1_200)
            options = form.frame.locator("[role=option]:visible").all()
    texts = [" ".join(o.inner_text().split()) for o in options]
    wanted = plain(text)
    match = next((i for i, t in enumerate(texts) if plain(t) == wanted), None)
    if match is None and control.field.kind == "suggest":
        # Suggestions are more detailed than what was typed: all its words must be in there.
        words = set(wanted.split())
        match = next((i for i, t in enumerate(texts) if words <= set(plain(t).split())), None)
        first = plain(re.split(r",", text)[0])
        if match is None:
            match = next((i for i, t in enumerate(texts) if plain(t).startswith(first)), None)
    if match is None:
        _close(form, control)
        raise PlaywrightError("The answer is not in the list")
    options[match].click()


def _enter(form: PageForm, control: Control, answer: Answer, content: bytes | None) -> None:
    box = form.at(control.mark)
    value = answer.value
    if answer.file:
        box.set_input_files(
            {"name": answer.file.name, "mimeType": answer.file.type, "buffer": content or b""}
        )
        settle(form.frame.page, 8_000)
    elif control.field.kind == "checkbox":
        _tick(form, control.mark, bool(value))
    elif control.widget in ("boxes", "buttons"):
        wanted = set(value) if isinstance(value, list) else {value}
        for mark, label in control.options:
            if control.widget == "buttons":
                if label in wanted:
                    form.at(mark).click()
            elif label in wanted:
                _tick(form, mark)
            elif control.field.kind == "multi":
                _tick(form, mark, False)
    elif control.widget == "native":
        box.select_option(label=value if isinstance(value, list) else str(value))
    elif control.widget == "combo":
        for text in value if isinstance(value, list) else [str(value)]:
            _choose(form, control, text)
    else:
        text = str(value)
        if control.field.kind == "date":
            text = _as_date(text, control)
        box.fill(text)
        box.evaluate("el => el.blur()")


def match(fields: list[FormField], names: dict[str, str], control: Control) -> FormField | None:
    """Which of the known fields a control is. Labels of upload fields may change after use."""
    for f in fields:
        if f.key == control.field.key:
            return f
    if control.name:
        same_name = [f for f in fields if names.get(f.key) == control.name]
        if len(same_name) == 1 and same_name[0].kind == control.field.kind:
            return same_name[0]
    return None


@dataclass
class Filled:
    problems: dict[str, str]  # field key to what is wrong
    new: list[FormField]  # required questions that nobody has answered yet
    form: PageForm


def fill(
    page: Page, fields: list[FormField], answers: dict[str, Answer], files: dict[str, bytes]
) -> Filled:
    """Enter the answers of this page of the form, then read it back and compare."""
    form = look(page)
    if form is None:
        raise BrowserError("The form disappeared while it was filled in.")
    names = {c.field.key: c.name for c in form.controls}
    # Uploads first: some sites read the resume and fill in fields from it.
    pending = [c for c in form.controls if c.field.kind == "file"]
    pending += [c for c in form.controls if c.field.kind != "file"]
    problems: dict[str, str] = {}
    for attempt in range(2):
        for control in pending:
            known = match(fields, names, control)
            answer = answers.get(known.key) if known else None
            if known is None or answer is None or answer.empty():
                continue
            control.field.kind = known.kind  # a list that offers matches only while typing
            if same(control, answer):
                continue
            try:
                _enter(form, control, answer, files.get(known.key))
            except PlaywrightError:
                continue  # comparing below finds it
        page.wait_for_timeout(400)
        form = look(page)
        if form is None:
            raise BrowserError("The form disappeared while it was filled in.")
        problems, pending, new = {}, [], []
        for control in form.controls:
            known = match(fields, names, control)
            if known is None:
                if control.field.required and not control.value:
                    new.append(control.field)
                continue
            control.field.kind = known.kind
            answer = answers.get(known.key)
            if answer is None or answer.empty():
                continue
            if not same(control, answer):
                problems[known.key] = "The page did not accept this answer."
                pending.append(control)
        # A field that is gone was hidden by the page because of another answer, and is not sent.
        # An upload may be replaced by the name of the file, which then has to be there.
        present = {f.key for c in form.controls if (f := match(fields, names, c))}
        for f in fields:
            given = answers.get(f.key)
            if (
                given
                and given.file
                and f.key not in present
                and given.file.name not in _texts(page)
            ):
                problems[f.key] = "The page did not take the file."
        if not pending or attempt:
            break
    return Filled(problems=problems, new=new, form=form)


# After the button --------------------------------------------------------------------------------


@dataclass
class Confirmed:
    text: str
    url: str
    reference: str | None


def _texts(page: Page) -> str:
    out = []
    for frame in page.frames:
        try:
            out.append(frame.locator("body").inner_text(timeout=2_000))
        except PlaywrightError:
            continue
    return "\n".join(out)


def says_done(page: Page) -> bool:
    return bool(_DONE.search(_texts(page)))


def confirmation(page: Page, said_before: bool) -> Confirmed | None:
    """Only the website's own words count, and only once its form is gone."""
    text = _texts(page)
    found = _DONE.search(text)
    if not found or said_before:
        return None
    form = look(page)
    if form and form.submit and any(c.field.kind in ("email", "file") for c in form.controls):
        return None
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    at = next((i for i, line in enumerate(lines) if _DONE.search(line)), 0)
    excerpt = " ".join(lines[at : at + 4])[:600]
    reference = _REFERENCE.search(" ".join(lines))
    return Confirmed(excerpt, page.url[:1000], reference[1] if reference else None)
