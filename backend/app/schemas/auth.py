import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, EmailStr, Field, StringConstraints

from app.schemas.common import Strict

Email = Annotated[EmailStr, AfterValidator(lambda v: v.lower())]
# Passwords are taken exactly as typed, spaces included.
NewPassword = Annotated[
    str, StringConstraints(min_length=10, max_length=128, strip_whitespace=False)
]
AnyPassword = Annotated[
    str, StringConstraints(min_length=1, max_length=128, strip_whitespace=False)
]


class Credentials(Strict):
    email: Email
    password: AnyPassword


class Registration(Strict):
    email: Email
    password: NewPassword


class EmailOnly(Strict):
    email: Email


class TokenOnly(Strict):
    token: str = Field(min_length=20, max_length=200)


class EmailVerification(TokenOnly):
    # Asked again so that whoever owns the inbox can only activate a password they chose.
    password: AnyPassword


class PasswordReset(TokenOnly):
    password: NewPassword


class PasswordChange(Strict):
    current_password: AnyPassword
    new_password: NewPassword


class PasswordConfirm(Strict):
    password: AnyPassword


class Message(Strict):
    message: str


class UserOut(Strict):
    id: uuid.UUID
    email: str
    created_at: datetime
    timezone: str | None


class SessionOut(Strict):
    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    user_agent: str | None
    is_current: bool
