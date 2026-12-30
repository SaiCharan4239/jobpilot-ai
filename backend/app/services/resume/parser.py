"""Choose an extraction engine, then verify its output against the resume text."""

import logging
from dataclasses import dataclass

from app.ai import claude
from app.core.config import get_settings
from app.schemas.resume import ExtraSection, ResumeContent
from app.services.resume import basic_parser, claude_parser
from app.services.resume.extract import Extracted
from app.services.resume.grounding import ground
from app.services.resume.isolated import read_file
from app.services.resume.sections import divide, style_of

log = logging.getLogger(__name__)


@dataclass
class ParseResult:
    content: ResumeContent
    engine: str
    warnings: list[str]


def _extra_sections(source: Extracted) -> list[ExtraSection]:
    """Sections without fields of their own are copied as they are."""
    out = []
    for section in divide(source.lines)[1]:
        if section.key == "extra":
            items = basic_parser.items_of([line.text for line in section.lines])
            out.append(
                ExtraSection(title=section.title[:200], items=[i[:1000] for i in items[:40]])
            )
    return out[:15]


def parse_resume(data: bytes, content_type: str) -> ParseResult:
    source = read_file(data, content_type)
    notes: list[str] = []
    settings = get_settings()
    if settings.anthropic_api_key:
        try:
            raw, engine = claude_parser.parse(source.text, source.links), settings.anthropic_model
        except claude.ClaudeError as exc:
            log.warning("Falling back to the basic parser: %s", exc)
            notes.append("AI extraction was unavailable, so the basic reader was used.")
            raw, engine = basic_parser.parse(source.text, source.links, source.lines), "basic"
    else:
        raw, engine = basic_parser.parse(source.text, source.links, source.lines), "basic"
    if engine == "basic":
        notes.append("Read by the basic reader. Check employers, job titles and dates closely.")
    content, warnings = ground(raw, source.text, source.links)
    content.extra_sections = _extra_sections(source)
    content.style = style_of(source, content)
    return ParseResult(content, engine, [*notes, *warnings])
