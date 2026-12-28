"""Classify sponsorship per job and country, from evidence only."""

from typing import Literal

from app.services.visa.statements import Statement

Sponsorship = Literal["confirmed", "likely", "unverified", "unavailable"]
ORDER: tuple[Sponsorship, ...] = ("confirmed", "likely", "unverified", "unavailable")


def classify(
    statements: list[Statement], country: str | None, registered: bool
) -> tuple[Sponsorship, str]:
    """Class and reason for one country. `registered`: the employer is on its official register.

    A register only shows that the employer may sponsor. It never makes a job "confirmed", and
    what the job says about itself always comes first.
    """
    signals = {s.signal for s in statements if s.country in (None, country)}
    refused = "refuses" in signals
    if refused and signals & {"offers", "may_offer"}:
        return "unverified", "The posting makes statements about sponsorship that do not agree."
    if refused:
        return "unavailable", "The posting says that it does not sponsor."
    if "may_offer" in signals:
        return "likely", "The posting says that sponsorship is possible, but not for everyone."
    if "offers" in signals:
        return "confirmed", "The posting says that it offers sponsorship."
    if "requires_citizenship" in signals:
        return "unavailable", "The posting asks for citizenship."
    if "requires_authorization" in signals:
        return "unavailable", "The posting asks for an existing right to work."
    if registered:
        return (
            "likely",
            "The posting does not mention sponsorship, but an employer with this name is on the "
            "official sponsor register.",
        )
    return "unverified", "The posting does not mention sponsorship."
