import logging

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import (
    account,
    analytics,
    applying,
    auth,
    automation,
    discovery,
    emails,
    notifications,
    profile,
    resumes,
    tailoring,
)
from app.api.deps import Db
from app.core.config import get_settings
from app.core.limits import BodyLimit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
settings = get_settings()
production = settings.environment == "production"

app = FastAPI(
    title=f"{settings.app_name} API",
    version="1.0.0",
    # The documentation is for developers. In production it only helps strangers.
    docs_url=None if production else "/api/docs",
    openapi_url=None if production else "/api/openapi.json",
    redoc_url=None,
)


@app.middleware("http")
async def guard(request: Request, call_next):
    """Refuse cross-site writes (on top of SameSite cookies), and set safe headers."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site", "same-origin")
        if (origin and origin != settings.frontend_url) or site == "cross-site":
            return JSONResponse(
                {"detail": {"code": "bad_origin", "message": "Request from an unknown origin."}},
                403,
            )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")
    return response


# Outermost, so that nothing reads a body before it is measured. The rest is room for the form.
app.add_middleware(BodyLimit, most=settings.resume_max_bytes + 1024 * 1024)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Name the field that is wrong. The rejected value is left out, as it may be a password."""
    fields = [
        {
            "path": ".".join(str(p) for p in e["loc"] if p != "body"),
            "message": e["msg"].removeprefix("Value error, "),
        }
        for e in exc.errors()
    ]
    return JSONResponse(
        {
            "detail": {
                "code": "invalid_input",
                "message": "Some fields need attention.",
                "fields": fields,
            }
        },
        422,
    )


api = APIRouter(prefix="/api")


@api.get("/health", tags=["system"])
def health(db: Db) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


for module in (
    auth,
    profile,
    resumes,
    tailoring,
    applying,
    analytics,
    automation,
    notifications,
    emails,
    account,
):
    api.include_router(module.router)
for router in (discovery.companies, discovery.jobs, discovery.runs, discovery.visa):
    api.include_router(router)
app.include_router(api)
