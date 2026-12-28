"""Work out countries from the locations that employers write."""

import re
import unicodedata
from functools import lru_cache

import geonamescache
import pycountry

from app.connectors.base import Place

ALIASES = {
    "uk": "GB", "u.k.": "GB", "great britain": "GB", "england": "GB", "scotland": "GB",
    "wales": "GB", "northern ireland": "GB", "usa": "US", "u.s.": "US", "u.s.a.": "US",
    "us": "US", "united states of america": "US", "america": "US", "uae": "AE",
    "u.a.e.": "AE", "emirates": "AE", "holland": "NL", "the netherlands": "NL",
    "deutschland": "DE", "espana": "ES", "italia": "IT", "south korea": "KR", "korea": "KR",
    "russia": "RU", "czech republic": "CZ", "turkey": "TR", "vietnam": "VN", "taiwan": "TW",
    "hong kong sar": "HK", "ivory coast": "CI", "brasil": "BR", "schweiz": "CH",
    "osterreich": "AT", "polska": "PL", "bolivia": "BO", "tanzania": "TZ", "iran": "IR",
    "nyc": "US", "ksa": "SA",
    "moldova": "MD", "venezuela": "VE", "macau": "MO", "palestine": "PS", "syria": "SY",
}  # fmt: skip
EU = ("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE").split()
REGIONS = {
    "european union": EU,
    "eu": EU,
    "dach": ["DE", "AT", "CH"],
    "benelux": ["BE", "NL", "LU"],
    "north america": ["US", "CA"],
    "nordics": ["DK", "FI", "IS", "NO", "SE"],
}
# State codes are only understood for these countries. Names work for every country.
_STATE_CODES = {
    code: {s.code.split("-")[1] for s in pycountry.subdivisions.get(country_code=code)}
    for code in ("US", "CA", "AU")
}
_SPLIT = re.compile(r"[,;/|()\[\]•·]|\s[-–—]\s|\bor\b|\band\b", re.I)
_NOISE = re.compile(
    r"\b(remote|hybrid|on-?site|office|hq|headquarters|only|based|anywhere in|within|"
    r"in the|greater|metro|area|region)\b",
    re.I,
)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


@lru_cache
def _country_names() -> dict[str, str]:
    names = {}
    for country in pycountry.countries:
        for attribute in ("name", "official_name", "common_name"):
            if value := getattr(country, attribute, None):
                names[_fold(value)] = country.alpha_2
    return names | ALIASES


@lru_cache
def _cities() -> dict[str, str]:
    """City name to country, where one city clearly outweighs others with the same name."""
    found: dict[str, dict[str, int]] = {}
    for city in geonamescache.GeonamesCache().get_cities().values():
        for name in {city["name"], *city["alternatenames"]}:
            if name.isascii() or name == city["name"]:
                by_country = found.setdefault(_fold(name), {})
                code = city["countrycode"]
                by_country[code] = max(by_country.get(code, 0), city["population"])
    result = {}
    for name, by_country in found.items():
        ranked = sorted(by_country.items(), key=lambda item: -item[1])
        if len(name) > 3 and (len(ranked) == 1 or ranked[0][1] >= 3 * ranked[1][1]):
            result[name] = ranked[0][0]
    # Large namesakes exist, but postings there name the country, which is used first.
    return result | {"barcelona": "ES", "hyderabad": "IN"}


def country_code(text: str) -> str | None:
    """ISO code for a country name or code, or None."""
    text = text.strip()
    if len(text) == 2 and pycountry.countries.get(alpha_2=text.upper()):
        return "GB" if text.upper() == "UK" else text.upper()
    if len(text) == 3 and text.isupper() and (hit := pycountry.countries.get(alpha_3=text)):
        return hit.alpha_2
    return _country_names().get(_fold(text))


@lru_cache
def _state_names() -> dict[str, str]:
    """State or province to country, where only one country has that name."""
    found: dict[str, set[str]] = {}
    for item in pycountry.subdivisions:
        found.setdefault(_fold(item.name), set()).add(item.country_code)
    return {name: min(codes) for name, codes in found.items() if len(codes) == 1}


def _from_code(code: str, city: str) -> str | None:
    """`DE` is Delaware or Germany, and `WA` is in the US and Australia. The city decides."""
    options = [country for country, codes in _STATE_CODES.items() if code in codes]
    if len(code) == 2 and pycountry.countries.get(alpha_2=code):
        options.append(code)
    known = _cities().get(_fold(city))
    if known in options:
        return known
    return options[0] if len(options) == 1 else None


def countries_of(place: Place) -> list[str]:
    """Countries for one place. An empty list means that it is not known, never a guess."""
    if place.country:
        folded = _fold(place.country)
        if folded in REGIONS:
            return list(REGIONS[folded])
        if code := country_code(place.country):
            return [code]
    whole = _fold(_NOISE.sub(" ", place.text)).strip(" ,-")
    if whole in REGIONS:
        return list(REGIONS[whole])
    segments = [s.strip(" .,-") for s in _SPLIT.split(_NOISE.sub(" ", place.text))]
    segments = [s for s in segments if s]
    codes: list[str] = []
    for segment in segments:
        folded = _fold(segment)
        if folded in REGIONS:
            codes += REGIONS[folded]
        elif code := _country_names().get(folded):
            # "Georgia" after a US city is the state
            state = folded == "georgia" and any(_cities().get(_fold(s)) == "US" for s in segments)
            codes.append("US" if state else code)
        elif len(segment) == 3 and segment.isupper() and (code := country_code(segment)):
            codes.append(code)
    if not codes:
        # "Austin, TX" and "Hyderabad, Telangana": more reliable than the city alone.
        for before, segment in zip(segments, segments[1:], strict=False):
            code = (
                _from_code(segment, before)
                if re.fullmatch(r"[A-Z]{2,3}", segment)
                else None
                if _fold(segment) in _cities()  # "London or Paris" names two cities
                else _state_names().get(_fold(segment))
            )
            codes += [code] if code else []
    if not codes:
        codes = [c for s in segments if (c := _cities().get(_fold(s)))]
    return list(dict.fromkeys(codes))
