"""Field types shared by the profile and resume schemas."""

from typing import Annotated
from urllib.parse import urlsplit

import pycountry
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, StringConstraints


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def clean_url(value: str) -> str:
    """Accept `linkedin.com/in/me`, and refuse anything that is not a plain web address."""
    url = value.strip()
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        host = ""
    if not host or parts.scheme not in ("http", "https") or "." not in host or " " in url:
        raise ValueError("Enter a web address such as https://example.com")
    return url


def _country(value: str) -> str:
    code = value.upper()
    if not pycountry.countries.get(alpha_2=code):
        raise ValueError(f"Unknown country code: {value}")
    return code


def _currency(value: str) -> str:
    code = value.upper()
    if not pycountry.currencies.get(alpha_3=code):
        raise ValueError(f"Unknown currency code: {value}")
    return code


def _dedupe(values: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for value in values:
        if value:
            seen.setdefault(value.casefold(), value)
    return list(seen.values())


Short = Annotated[str, StringConstraints(max_length=200, strip_whitespace=True)]
Line = Annotated[str, StringConstraints(max_length=1000, strip_whitespace=True)]
Required = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
OptShort = Annotated[Short | None, BeforeValidator(_blank_to_none)]
OptText = Annotated[
    Annotated[str, StringConstraints(max_length=5000, strip_whitespace=True)] | None,
    BeforeValidator(_blank_to_none),
]
Url = Annotated[str, StringConstraints(max_length=500), AfterValidator(clean_url)]
OptUrl = Annotated[Url | None, BeforeValidator(_blank_to_none)]
Country = Annotated[str, StringConstraints(min_length=2, max_length=2), AfterValidator(_country)]
OptCountry = Annotated[Country | None, BeforeValidator(_blank_to_none)]
Currency = Annotated[str, StringConstraints(min_length=3, max_length=3), AfterValidator(_currency)]
OptCurrency = Annotated[Currency | None, BeforeValidator(_blank_to_none)]
Tags = Annotated[list[Short], AfterValidator(_dedupe)]
Lines = Annotated[list[Line], AfterValidator(lambda v: [line for line in v if line])]
