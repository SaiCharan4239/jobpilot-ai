from app.connectors.base import Connector
from app.connectors.enterprise import Oracle, Workday
from app.connectors.platforms import Ashby, Greenhouse, Lever, LeverEU, SmartRecruiters
from app.connectors.sites import Google, ICims, Site

CONNECTORS: dict[str, Connector] = {
    c.id: c
    for c in (
        Greenhouse(),
        Lever(),
        LeverEU(),
        Ashby(),
        SmartRecruiters(),
        Workday(),
        Oracle(),
        ICims(),
        Google(),
        Site(),
    )
}
# Boards that exist under a short name, which can be tried when only the company is known.
BY_NAME = ("greenhouse", "lever", "lever_eu", "ashby", "smartrecruiters")

__all__ = ["BY_NAME", "CONNECTORS", "Connector"]
