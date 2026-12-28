from app.connectors.base import Connector
from app.connectors.platforms import Ashby, Greenhouse, Lever, LeverEU, SmartRecruiters

CONNECTORS: dict[str, Connector] = {
    c.id: c for c in (Greenhouse(), Lever(), LeverEU(), Ashby(), SmartRecruiters())
}

# Recognised so that people get a clear answer, but not readable yet.
UNSUPPORTED: dict[str, tuple[str, ...]] = {
    "Workday": ("myworkdayjobs.com", "myworkdaysite.com"),
    "iCIMS": ("icims.com",),
    "Oracle Recruiting": ("oraclecloud.com", "taleo.net"),
    "SAP SuccessFactors": ("successfactors.com", "successfactors.eu", "jobs2web.com"),
    "Workable": ("apply.workable.com",),
    "Teamtailor": ("teamtailor.com",),
    "Personio": ("jobs.personio.de", "jobs.personio.com"),
    "Recruitee": ("recruitee.com",),
}

__all__ = ["CONNECTORS", "UNSUPPORTED", "Connector"]
