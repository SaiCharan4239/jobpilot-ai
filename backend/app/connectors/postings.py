"""Find job postings on ordinary web pages: links to them, and what a posting page says."""

import html as html_text
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from app.connectors.base import Place, RawJob, employment_type, parse_time, to_salary

_JOB_PATH = re.compile(
    r"(^|[/_.-])(jobs?|careers?|positions?|vacanc(y|ies)|openings?|opportunit(y|ies)|roles?|"
    r"requisitions?|postings?|stellen\w*|karriere|emplois?|offres?|empleos?|vacatures?|ofertas?)"
    r"([/_.-]|$)",
    re.I,
)
_NOT_A_JOB = re.compile(
    r"(^|/)(login|sign-?in|register|privacy|terms|cookies?|faqs?|benefits|teams?|departments?|"
    r"locations?|about|blog|news|stories|events?|search|alerts?|saved|categor(y|ies)|apply|"
    r"students?|interns?|internships?|culture|life|diversity|how-we-hire|page)(/|$|\?)",
    re.I,
)
_ID_KEYS = re.compile(
    r"^(gh_jid|ashby_jid|job_?id|jid|id|req(uisition)?_?id|position_?id|vacancy_?id|pid)$", re.I
)
_NOT_CONTENT = (
    "script style noscript template svg nav header footer form aside dialog button"
).split()
_GENERIC = re.compile(
    r"^\W*(apply( now)?|view( (role|job|position|details))?|learn more|read more|details|more|"
    r"see (role|job|more|details)|open|share|save|copy link)\W*$",
    re.I,
)
_UUID = re.compile(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", re.I)


@dataclass
class Listed:
    """A link to a posting, with the text around it."""

    id: str
    url: str
    title: str | None = None
    near: list[str] = field(default_factory=list)


def _site(host: str) -> str:
    """The part of a host name that belongs to one owner, near enough: `jobs.sap.com`: `sap.com`."""
    parts = host.lower().removeprefix("www.").split(".")
    short = len(parts) > 2 and len(parts[-2]) <= 3 and len(parts[-1]) == 2  # co.uk
    return ".".join(parts[-3:] if short else parts[-2:])


def same_site(a: str, b: str) -> bool:
    return _site(urlsplit(a).hostname or "") == _site(urlsplit(b).hostname or "")


def _identity(url: str) -> tuple[str, str] | None:
    """(what all postings of this site have in common, the part that names this one)."""
    parts = urlsplit(url)
    segments = [unquote(s) for s in parts.path.split("/") if s]
    keys = [(k, v) for k, v in parse_qsl(parts.query) if _ID_KEYS.match(k) and re.search(r"\d", v)]
    if keys and _JOB_PATH.search(f"{parts.path}?{parts.query}"):
        return f"{parts.hostname}{parts.path}?{keys[0][0]}", keys[0][1]
    if not _JOB_PATH.search(parts.path) and not _JOB_PATH.search(parts.hostname or ""):
        return None
    for at in range(len(segments) - 1, -1, -1):
        s = segments[at]
        # A long number names the posting whatever the words next to it say.
        strong = _UUID.search(s) or re.search(r"\d{5,}", s)
        if strong or re.fullmatch(r"[A-Za-z]{0,5}-?\d{2,}", s):
            return f"{parts.hostname}/{'/'.join(segments[:at])}/#", strong[0] if strong else s
    last = segments[-1] if segments else ""
    if (
        len(segments) >= 2
        and (last.count("-") >= 1 or len(last) > 12)
        and not _NOT_A_JOB.search(parts.path)
    ):
        # Readable addresses without a number: /careers/senior-chef
        if _JOB_PATH.search("/".join(segments[:-1])) or _JOB_PATH.search(parts.hostname or ""):
            return f"{parts.hostname}/{'/'.join(segments[:-1])}/~", last
    return None


def _clean(url: str) -> str:
    """Without tracking and tabs, but with what names the posting."""
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query) if _ID_KEYS.match(k)]
    return parts._replace(query=urlencode(kept), fragment="").geturl()


def _texts(tag: Tag) -> list[str]:
    return [" ".join(t.split()) for t in tag.stripped_strings]


def group(urls: list[str]) -> dict[str, dict[str, str]]:
    """Addresses that look like postings: template to {id: address}."""
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for url in urls:
        try:
            if found := _identity(url):
                out[found[0]].setdefault(found[1][:200], _clean(url))
        except ValueError:
            continue
    return dict(out)


def best_group(groups: dict[str, dict[str, str]], prefer: str = "") -> dict[str, str]:
    """The kind of address most postings have. English pages win over their translations."""
    if not groups:
        return {}

    def rank(template: str) -> tuple:
        numbered = template.endswith("#") or "?" in template
        english = bool(re.search(r"/en(-[a-z]{2})?/", template, re.I))
        return (template == prefer, numbered, english, len(groups[template]))

    return groups[max(groups, key=rank)]


def job_links(page: str, base: str) -> list[Listed]:
    """The postings that a page links to, with their titles as far as the page gives them."""
    soup = BeautifulSoup(page, "html.parser")
    if (tag := soup.find("base", href=True)) and isinstance(tag, Tag):
        base = urljoin(base, str(tag["href"]))
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    anchors: dict[str, list[Tag]] = defaultdict(list)
    for link in soup.find_all("a", href=True):
        try:
            url = urljoin(base, str(link["href"]))
        except ValueError:
            continue
        if url.startswith("https:") and same_site(url, base):
            anchors[url].append(link)
    wanted = best_group(group(list(anchors)))
    by_id: dict[str, list[Tag]] = defaultdict(list)
    ids = set(wanted)
    owner: dict[int, str] = {}
    for url, links in anchors.items():
        found = _identity(url)
        if found and found[1][:200] in ids and _clean(url).split("?")[0]:
            for link in links:
                by_id[found[1][:200]].append(link)
                owner[id(link)] = found[1][:200]
    out = []
    for job_id, url in wanted.items():
        item = Listed(job_id, url)
        links = by_id.get(job_id, [])
        named = [
            t
            for link in links
            for t in (" ".join(_texts(link)), str(link.get("aria-label") or ""))
            if t and not _GENERIC.match(t)
        ]
        # Climb to the part of the page that is about this posting alone.
        if links:
            card = links[0]
            while isinstance(card.parent, Tag) and card.parent.name not in (
                "body",
                "html",
                "[document]",
            ):
                others = {owner.get(id(a)) for a in card.parent.find_all("a", href=True)} - {
                    None,
                    job_id,
                }
                if others:
                    break
                card = card.parent
            item.near = [t for t in _texts(card) if len(t) < 120][:25]
            heading = card.find(["h1", "h2", "h3", "h4", "h5"])
            if isinstance(heading, Tag) and (words := _texts(heading)):
                item.title = words[0]
        if not item.title and named:
            item.title = re.sub(r"^(learn|read) more about\s+", "", min(named, key=len), flags=re.I)
        if not item.title:
            item.title = next((t for t in item.near if len(t) > 3 and not _GENERIC.match(t)), None)
        out.append(item)
    return out


def next_page(page: str, base: str) -> str | None:
    soup = BeautifulSoup(page, "html.parser")
    for link in soup.find_all(["a", "link"], href=True):
        rel = link.get("rel") or []
        label = f"{link.get('aria-label') or ''} {link.get_text(' ')}".strip()
        if "next" in rel or re.fullmatch(r"\W*(go to )?next( page)?\W*", label, re.I):
            url = urljoin(base, str(link["href"]))
            if same_site(url, base) and url.startswith("https:") and url != base:
                return url
    return None


def place_in(texts: list[str], site: str = "") -> list[Place]:
    """Short texts that name a place somewhere on earth."""
    from app.services.discovery.places import countries_of  # it builds on the connectors

    out: list[Place] = []
    for text in texts:
        for part in re.split(r"\s*[;|•·]\s*|\s+[–—]\s+", text):
            part = part.strip(" ,")
            if part.casefold() in _site(site).split("."):
                continue  # the company's own name, which can also be a town
            if 2 < len(part) < 70 and part.count(" ") < 8 and countries_of(Place(part)):
                if Place(part) in out:
                    continue
                out.append(Place(part))
    return out[:8]


# One posting ----------------------------------------------------------------------------------


def _find_posting(node: Any) -> dict[str, Any] | None:
    if isinstance(node, list):
        return next((hit for item in node if (hit := _find_posting(item))), None)
    if isinstance(node, dict):
        kind = node.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return node
        return _find_posting(node.get("@graph")) or _find_posting(node.get("mainEntity"))
    return None


def _text(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("value") or ""
    if isinstance(value, list):
        return ", ".join(filter(None, (_text(v) for v in value)))
    return html_text.unescape(str(value or "")).strip()


def _structured_places(data: dict[str, Any]) -> list[Place]:
    out = []
    where = data.get("jobLocation") or []
    for item in where if isinstance(where, list) else [where]:
        address = item.get("address") if isinstance(item, dict) else item
        if isinstance(address, list):
            address = address[0] if address else None
        if isinstance(address, dict):
            country = _text(address.get("addressCountry")) or None
            names = [_text(address.get(k)) for k in ("addressLocality", "addressRegion")]
            text = ", ".join(dict.fromkeys(n for n in names if n and n.upper() != "N/A"))
            out.append(Place(text or country or "", country))
        elif address:
            out.append(Place(_text(address)))
    if not out:
        need = data.get("applicantLocationRequirements") or []
        for item in need if isinstance(need, list) else [need]:
            if name := _text(item):
                out.append(Place(name))
    return out


def structured(page: str) -> dict[str, Any] | None:
    """The posting as described for search engines (schema.org), as JSON or in the markup."""
    soup = BeautifulSoup(page, "html.parser")
    for script in soup.find_all("script", type=re.compile(r"ld\+json", re.I)):
        try:
            data = json.loads(script.get_text(), strict=False)
        except ValueError:
            continue
        if found := _find_posting(data):
            return found
    box = soup.find(itemtype=re.compile(r"schema\.org/JobPosting", re.I))
    if not isinstance(box, Tag):
        return None

    def prop(name: str, markup: bool = False) -> str | None:
        tag = box.find(itemprop=name)
        if not isinstance(tag, Tag):
            return None
        if markup:
            return tag.decode_contents()
        return str(tag.get("content") or tag.get("datetime") or " ".join(_texts(tag))) or None

    return {
        "title": prop("title"),
        "description": prop("description", markup=True),
        "datePosted": prop("datePosted"),
        "employmentType": prop("employmentType"),
        "jobLocation": {
            "address": {
                key: prop(key) for key in ("addressLocality", "addressRegion", "addressCountry")
            }
            if box.find(itemprop="addressLocality") or box.find(itemprop="addressCountry")
            else prop("jobLocation") or prop("address")
        },
    }


def _main_text(soup: BeautifulSoup) -> Tag | None:
    """The part of a page with the most running text, without menus and footers."""
    for tag in soup(
        [
            "script",
            "style",
            "noscript",
            "template",
            "svg",
            "nav",
            "header",
            "footer",
            "form",
            "aside",
            "dialog",
        ]
    ):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body
    if not isinstance(root, Tag):
        return None

    def size(tag: Tag) -> int:
        return sum(len(p.get_text(" ", strip=True)) for p in tag.find_all(["p", "li"]))

    best = root
    while True:
        inner = [c for c in best.find_all(["div", "section", "article"], recursive=False)]
        if best.name in ("p", "li"):
            break
        fuller = max(inner, key=size, default=None)
        if fuller is None or size(fuller) < 0.8 * max(size(best), 1):
            break
        best = fuller
    return best


def _first(read: Callable[[str], str | None], texts: list[str]) -> str | None:
    return next((hit for t in texts if (hit := read(t))), None)


def _workplace(near: list[str]) -> str | None:
    for kind, words in (
        ("remote", r"(fully )?remote( eligible)?"),
        ("hybrid", r"hybrid( work(ing)?)?"),
        ("onsite", r"on-?\s?site|in[- ]office"),
    ):
        if any(re.fullmatch(rf"\W*({words})\W*", t, re.I) for t in near):
            return kind
    return None


def _reads_like_a_job(markup: str) -> bool:
    words = BeautifulSoup(markup, "html.parser").get_text(" ", strip=True).lower()
    hints = re.findall(r"\b(you|experience|responsib|requirement|qualif|role|team|skills)", words)
    return len(words) >= 300 and len(hints) >= 4


def _embedded(page: str) -> str | None:
    """A description that the page carries as data and shows only with its scripts."""
    soup = BeautifulSoup(page, "html.parser")
    streamed, others = [], []
    for script in soup.find_all("script"):
        text = script.get_text()
        if chunk := re.search(r'__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', text, re.S):
            streamed.append(str(json.loads(chunk[1], strict=False)))
        elif len(text) > 400:
            others.append(text)
    data = "".join(streamed)
    rest, found = data, []
    for block in re.finditer(r"(?<![0-9a-zA-Z])[0-9a-f]+:T([0-9a-f]+),", data):
        size = int(block[1], 16)  # in bytes
        # A character takes one to four bytes, so this many characters are always enough.
        text = data[block.end() : block.end() + size].encode()[:size].decode("utf-8", "ignore")
        found.append(text)
        rest = rest.replace(text, "")
    for text in (rest, *others):
        for literal in re.finditer(r'"(?:[^"\\]|\\.){300,}"', text):
            try:
                found.append(str(json.loads(literal[0], strict=False)))
            except ValueError:
                continue
    texts = {
        t
        for t in (html_text.unescape(f) if "&lt;" in f else f for f in found)
        if re.search(r"<(p|li|br|div)\b", t) and _reads_like_a_job(t)
    }
    # Several long texts would be several postings, and it is not clear which one this is.
    return max(texts, key=len) if 0 < len(texts) <= 3 else None


def read_posting(page: str, item: Listed, url: str) -> RawJob | None:
    """A posting from its page, or None if the page does not look like one."""
    host = urlsplit(url).hostname or ""
    data = structured(page)
    if data and data.get("title") and data.get("description"):
        kind = data.get("employmentType")
        pay = data.get("baseSalary") if isinstance(data.get("baseSalary"), dict) else {}
        amount = pay.get("value") if isinstance(pay.get("value"), dict) else {}
        text = str(data["description"])
        if "<" not in text and "&lt;" in text:
            text = html_text.unescape(text)
        if "<" not in text:
            text = "".join(f"<p>{html_text.escape(line)}</p>" for line in text.splitlines() if line)
        return RawJob(
            external_id=item.id,
            title=_text(data["title"]),
            url=url,
            apply_url=url,
            places=_structured_places(data) or place_in(item.near, host),
            description_html=text,
            department=_text(data.get("occupationalCategory"))[:200] or None,
            workplace="remote" if data.get("jobLocationType") == "TELECOMMUTE" else None,
            employment=employment_type(kind[0] if isinstance(kind, list) and kind else kind),
            salary=to_salary(
                amount.get("minValue") or amount.get("value"),
                amount.get("maxValue") or amount.get("value"),
                pay.get("currency"),
                str(amount.get("unitText") or "").lower() or None,
            )
            if str(amount.get("unitText") or "").lower() in ("year", "month", "week", "day", "hour")
            else None,
            posted_at=parse_time(data.get("datePosted")),
        )
    soup = BeautifulSoup(page, "html.parser")
    name = soup.find("meta", property="og:title")
    heading = soup.find("h1")
    whole = _text(name.get("content")) if isinstance(name, Tag) else ""
    whole = whole or (soup.title.get_text(" ", strip=True) if soup.title else "")
    title = re.split(r"\s+[|—–]\s+|\s+-\s+(?=[^-]*(?:careers?|jobs?)\b)", whole)[0].strip()
    first = " ".join(_texts(heading)) if isinstance(heading, Tag) else ""
    if first and (not title or first.casefold() in whole.casefold()):
        title = first
    title = title or item.title or ""
    near = item.near or []
    body = _main_text(soup)
    if not title:
        return None
    markup = body.decode_contents() if body else ""
    if not _reads_like_a_job(markup):
        markup = _embedded(page) or ""
        if not markup:
            return None
    places = place_in([t for t in near if t != title], host) or place_in(
        [t for t in (_texts(body)[:40] if body else []) if t != title], host
    )
    return RawJob(
        external_id=item.id,
        title=title[:300],
        url=url,
        apply_url=url,
        places=places,
        description_html=markup,
        workplace=_workplace(near),
        employment=_first(employment_type, [t for t in near if len(t) < 30]),
    )
