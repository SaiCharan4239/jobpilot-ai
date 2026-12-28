from fastapi import HTTPException


class ApiError(HTTPException):
    """Error with a stable machine-readable code and a message fit to show a person."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None) -> None:
        super().__init__(status, {"code": code, "message": message}, headers)


def not_found(what: str) -> ApiError:
    # Also used for records owned by someone else, so their existence is not revealed.
    return ApiError(404, "not_found", f"{what} not found.")
