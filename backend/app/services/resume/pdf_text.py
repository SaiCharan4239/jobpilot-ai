"""Text of a PDF page as a person reads it: right symbols, and wrapped lines joined.

A PDF stores glyphs at positions. It does not store which lines form one bullet point, and
symbols are often stored as numbers whose meaning depends on the font.
"""

import re
from collections import Counter
from functools import lru_cache
from typing import Any

from pdfminer.encodingdb import EncodingDB, name2unicode
from pdfplumber.page import Page
from reportlab.pdfbase import _fontdata

BULLETS = "•●▪◦‣∙·*⁃■□◆◇❖►▸➢➤✓✔➔→–-"
_CID = re.compile(r"\(cid:(\d+)\)")
# WinAnsi shows a bullet for codes without a character of their own, and 127 is the usual one.
_CID_BULLETS = {127, 149}
_MARKER = re.compile(rf"^(?:[{re.escape(BULLETS)}]|o(?=\s+[A-Z]))\s+")
_LABEL = re.compile(r"^[A-Z][^:,;|]{1,58}:\s")
_DINGBATS = {
    **dict.fromkeys((0x33, 0x34, 0x35), "✓"),
    **dict.fromkeys((0x6C, 0x6D), "●"),
    **dict.fromkeys((0x6E, 0x6F, 0x70, 0x71, 0x72), "■"),
    **dict.fromkeys((0x75, 0x76), "◆"),
    **dict.fromkeys(range(0xD4, 0xFF), "→"),
}
_WINGDINGS = {
    0x6C: "●",
    0x6E: "■",
    0x71: "■",
    0x76: "◆",
    0x9F: "•",
    0xA7: "▪",
    0xA8: "■",
    0xD8: "➢",
    0xE0: "→",
    0xE8: "→",
    0xF0: "→",
    0xFC: "✓",
}


@lru_cache
def _symbol_font() -> dict[int, str]:
    out = {}
    for code, name in enumerate(_fontdata.encodings["SymbolEncoding"]):
        try:
            out[code] = name2unicode(name) if name else ""
        except (KeyError, ValueError):
            continue
    return {code: text for code, text in out.items() if text}


@lru_cache
def _codes() -> dict[str, int]:
    """Characters back to codes, for fonts that were read with the standard alphabet."""
    return {text: code for code, text in EncodingDB.std2unicode.items()}


def _table(font: str) -> dict[int, str] | None:
    name = font.rpartition("+")[2].casefold()
    if "wingdings" in name:
        return _WINGDINGS
    if "dingbats" in name:
        return _DINGBATS
    return _symbol_font() if name.startswith("symbol") else None


def _character(text: str, font: str) -> str:
    table = _table(font)
    if found := _CID.fullmatch(text):
        code = int(found.group(1))
        if table:
            return table.get(code, " ")
        # Other unknown glyphs stay marked, as `_known_marks` may still recognise them.
        return "•" if code in _CID_BULLETS else text
    if len(text) == 1 and 0xF000 <= ord(text) <= 0xF0FF:  # how Word stores symbols
        return (table or _WINGDINGS | {0xB7: "•"}).get(ord(text) - 0xF000, "•")
    if table and text in _codes():
        return table.get(_codes()[text], text)
    return text


def _known_marks(lines: list[dict[str, Any]]) -> None:
    """An unreadable glyph that opens several lines is a bullet. Any other is left out."""
    opening = Counter(
        m.group() for line in lines if (m := _CID.match(line["text"])) and line["text"][m.end() :]
    )
    for line in lines:
        text = line["text"]
        if (m := _CID.match(text)) and opening[m.group()] > 1:
            text = f"• {text[m.end() :].lstrip()}"
        line["text"] = " ".join(_CID.sub(" ", text).split()) if _CID.search(text) else text


def _glyphs(line: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in line["chars"] if not c["text"].isspace()]


def _style(char: dict[str, Any]) -> tuple[str, float]:
    return char["fontname"], round(char["size"], 1)


def _text_start(line: dict[str, Any]) -> float:
    """Where the text after a bullet begins."""
    glyphs = _glyphs(line)
    return glyphs[min(1, len(glyphs) - 1)]["x0"]


def _columns(line: dict[str, Any]) -> list[float]:
    """Where text goes on after a wide gap, such as dates to the right of an employer."""
    glyphs = _glyphs(line)
    return [
        b["x0"]
        for a, b in zip(glyphs, glyphs[1:], strict=False)
        if b["x0"] - a["x1"] > 2.5 * a["size"]
    ]


def _first_word_width(line: dict[str, Any]) -> float:
    letters = []
    for char in line["chars"]:
        if char["text"].isspace():
            break
        letters.append(char)
        if len(letters) == len(line["text"].split(" ", 1)[0]):
            break
    return letters[-1]["x1"] - letters[0]["x0"] if letters else 0


def _continues(first: dict, before: dict, line: dict, right: float | None) -> bool:
    """Whether `line` goes on with the paragraph that began at `first`."""
    if _MARKER.match(line["text"]) or _LABEL.match(line["text"]):
        return False
    same_page = before["page"] == line["page"]
    height = line["bottom"] - line["top"]
    if same_page and line["top"] - before["bottom"] > 0.9 * height:
        return False  # a larger gap separates paragraphs
    marked = bool(_MARKER.match(first["text"]))
    if marked and line["x0"] > first["x0"] + 1.5:
        # Indented like the text of the bullet, not like its marker.
        return line["x0"] < _text_start(first) + 12
    if any(abs(x - line["x0"]) < 2 and x < line["width"] / 2 for x in _columns(first)):
        return True  # a label on the left, and its text in a column of its own
    if _columns(before) or _columns(line) or right is None:
        return False
    if _style(_glyphs(before)[-1]) != _style(_glyphs(line)[0]):
        return False
    # The line was broken because the next word did not fit any more.
    space = 0.2 * _glyphs(line)[0]["size"]
    return before["x1"] + space + _first_word_width(line) > right - 1


def _joined(text: str, more: str) -> str:
    # "cross-" and "functional" belong together. The hyphen stays, as it may be part of the word.
    return text + more if re.search(r"\w-$", text) and more[:1].islower() else f"{text} {more}"


def page_lines(page: Page, number: int) -> list[dict[str, Any]]:
    for char in page.chars:
        char["text"] = _character(char["text"], char.get("fontname") or "")
    lines = page.extract_text_lines(x_tolerance=1.5, return_chars=True)
    return [{**line, "page": number, "width": page.width} for line in lines if _glyphs(line)]


def join_lines(lines: list[dict[str, Any]]) -> list[str]:
    _known_marks(lines)
    lines = [line for line in lines if line["text"].strip()]
    if not lines:
        return []
    right = max(line["x1"] for line in lines)
    # Without lines that reach across the page there is no edge to break them at.
    edge = right if right > 0.7 * max(line["width"] for line in lines) else None
    out: list[str] = []
    first = before = lines[0]
    for line in lines:
        if out and _continues(first, before, line, edge):
            out[-1] = _joined(out[-1], line["text"].strip())
        else:
            out.append(line["text"].strip())
            first = line
        before = line
    return out
