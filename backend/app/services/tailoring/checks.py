"""Decide whether a rewritten text still says only what the original said.

Claude is asked not to invent anything, but that is not relied on. A rewrite may use the words of
the original, other spellings of its skills, listed synonyms, and a few words without content.
Everything else is refused. The reason is only for the log and the tests.
"""

import re
import unicodedata

from app.services.matching.skills import find_skills

_TOKEN = re.compile(r"[^\W_]+(?:[+#]+)?(?:['’][a-z]+)?")

_FUNCTION = """
a an and are as at be been being both but by can during each for from had has have i in into is
it its me more most my no not of on onto or other our out over own per so such than that the
their them then these they this those through to under until up used using via was we were when
where which while who whose will with within without you your across after also any before
between including
""".split()

# Words that say nothing about what was done, how well, or how big it was.
_NEUTRAL = """
work worked working role experience experienced background professional use used using focus focused
area related relevant include included including
""".split()

# Words that may stand in for each other. A word is allowed if its text has one of its group.
_SYNONYMS = [
    set(group.split())
    for group in (
        "build built develop developed create created implement implemented make made",
        "cut reduce reduced lower lowered decrease decreased",
        "improve improved enhance enhanced",
        "write wrote written author authored",
        "run ran running operate operated",
        "fix fixed resolve resolved solve solved",
        "move moved migrate migrated",
        "test tested verify verified check checked",
        "help helped assist assisted support supported",
        "work worked collaborate collaborated",
        "begin began start started",
        "teach taught instruct instructed",
        "sell sold",
        "engineer developer",
        "client customer",
    )
]

# Claims that the original has to make itself.
_STRONGER = """
lead led leader leadership manage manager managing head headed direct director oversee oversaw
supervise mentor coach train architect architected spearhead pioneer own owned owner found
founded founder chief principal senior staff master expert expertise specialist authority
advanced proficient proficiency fluent extensive deep strong solid proven outstanding excellent
exceptional award win won champion best top leading world class global international enterprise
large major massive critical significant significantly substantial substantially dramatic
dramatically drastic drastically greatly highly successfully entire whole sole solely
independently single-handedly certified licensed accredited qualified first every always never
complete end-to-end seasoned accomplished exceed exceeded outperform revenue profit million
billion thousand hundred dozen dozens hundreds thousands millions billions double doubled triple
tripled quadruple quadrupled half twice two three four five six seven eight nine ten eleven
twelve fifteen twenty thirty forty fifty percent percentage decade decades
""".split()

# If the original is modest, the rewrite has to stay modest.
_MODEST = {
    "help": r"help\w*|assist\w*|support\w*",
    "assist": r"help\w*|assist\w*|support\w*",
    "contribut": r"contribut\w*|help\w*|assist\w*|support\w*",
    "particip": r"particip\w*|contribut\w*|took part|help\w*",
    "learn": r"learn\w*",
    "familiar": r"familiar\w*|basic\w*",
    "basic": r"basic\w*|familiar\w*",
    "beginner": r"beginner\w*|basic\w*",
    "exposure": r"exposure|exposed|familiar\w*",
    "exposed": r"exposure|exposed|familiar\w*",
    "shadow": r"shadow\w*",
    "part of": r"part of|contribut\w*|with (a|the) team|member",
    "intern": r"intern\w*",
    "trainee": r"trainee\w*|training",
}


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold().replace("’", "'")


def _stem(word: str) -> str:
    word = word.removesuffix("'s")
    for ending in ("ing", "ed"):  # "cutting", "planned"
        stem = word.removesuffix(ending)
        if stem != word and len(stem) >= 3:
            return stem[:-1] if stem[-1] == stem[-2] and len(stem) > 3 else stem.removesuffix("e")
    for ending in ("ations", "ation", "ings", "ments", "ment", "ers", "er", "ies", "ied"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    for ending in ("es", "s", "e", "y", "ly"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def _stems(words: list[str]) -> set[str]:
    return {_stem(w) for w in words}


_FUNCTION_SET = set(_FUNCTION)
_NEUTRAL_STEMS = _stems(_NEUTRAL)
_GROUPS = [_stems(list(group)) for group in _SYNONYMS]
_STRONGER_STEMS = _stems(_STRONGER)


def words_of(text: str) -> list[str]:
    return _TOKEN.findall(_fold(text))


def new_words(text: str, source: str) -> list[str]:
    """Words, numbers and skills in `text` that `source` does not contain, as written."""
    known = _stems(words_of(source))
    skills = set(find_skills(source))
    # `PostgreSQL` is fine where the source says `Postgres`.
    for token in _TOKEN.findall(text):
        if skills & set(find_skills(token)):
            known.add(_stem(_fold(token)))
    out: dict[str, str] = {}
    for token in _TOKEN.findall(text):
        word = _fold(token)
        if word not in _FUNCTION_SET and _stem(word) not in known:
            out.setdefault(_stem(word), token)
    return list(out.values())


def problem_with(after: str, source: str, posting: str) -> str | None:
    """Why a rewrite may say more than its source, or None if it is safe."""
    if added := set(find_skills(after)) - set(find_skills(source)):
        return f"new skill: {sorted(added)[0]}"
    novel = new_words(after, source)
    said = _stems(words_of(source))
    posted = _stems(words_of(posting))
    starts = {m[1] for m in re.finditer(r"(?:^|[.!?:]\s+|\n)\W*([^\W_]+)", after)}
    for token in novel:
        word = _fold(token)
        stem = _stem(word)
        if any(c.isdigit() for c in word):
            return f"new number: {token}"
        if stem in _STRONGER_STEMS:
            return f"stronger claim: {token}"
        if stem in _NEUTRAL_STEMS or any(stem in g and g & said for g in _GROUPS):
            continue
        if not token.islower() and token not in starts:
            return f"new name: {token}"
        if stem in posted:
            return f"taken from the posting: {token}"
        return f"not in the resume: {token}"
    # The same digits with another unit would be a new fact: "40 ms" is not "40%".
    amounts = re.findall(r"\d[\d.,]*\s*(?:%|[^\W\d_]+)?", _fold(after))
    original = re.sub(r"\s+", "", _fold(source))
    for amount in amounts:
        number = re.match(r"\d[\d.,]*\d|\d", amount)
        percent = "%" in amount
        if (
            number
            and percent
            and not re.search(rf"(?<!\d){re.escape(number[0])}(%|percent)", original)
        ):
            return f"new number: {amount}"
    return None


def loses_modesty(after: str, before: str) -> bool:
    """`Helped to build` must not become `Built`."""
    old, new = _fold(before), _fold(after)
    return any(
        re.search(rf"\b{word}", old) and not re.search(rf"\b(?:{kept})\b", new)
        for word, kept in _MODEST.items()
    )
