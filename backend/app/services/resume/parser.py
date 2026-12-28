"""Choose an extraction engine, then verify its output against the resume text."""

import logging
from dataclasses import dataclass

from app.ai import claude
from app.core.config import get_settings
from app.schemas.resume import ResumeContent
from app.services.resume import basic_parser, claude_parser
from app.services.resume.extract import extract
from app.services.resume.grounding import ground

log = logging.getLogger(__name__)


@dataclass
class ParseResult:
    content: ResumeContent
    engine: str
    warnings: list[str]


def parse_resume(data: bytes, content_type: str) -> ParseResult:
    source = extract(data, content_type)
    notes: list[str] = []
    settings = get_settings()
    if settings.anthropic_api_key:
        try:
            raw, engine = claude_parser.parse(source.text, source.links), settings.anthropic_model
        except claude.ClaudeError as exc:
            log.warning("Falling back to the basic parser: %s", exc)
            notes.append("AI extraction was unavailable, so the basic reader was used.")
            raw, engine = basic_parser.parse(source.text, source.links), "basic"
    else:
        raw, engine = basic_parser.parse(source.text, source.links), "basic"
    if engine == "basic":
        notes.append("Read by the basic reader. Check employers, job titles and dates closely.")
    content, warnings = ground(raw, source.text, source.links)
    return ParseResult(content, engine, [*notes, *warnings])
