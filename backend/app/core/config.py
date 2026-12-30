"""Application settings, read from environment variables (and `.env` in development)."""

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "JobPilot AI"
    # Public origin of the web app. Used for links in emails and for the CSRF origin check.
    frontend_url: str = "http://localhost:3000"
    # Load balancers in front of the web app that append to X-Forwarded-For. The Next.js server
    # does not count: it passes the header on unchanged, so with 0 the header is not trusted.
    trusted_proxy_hops: int = 0

    database_url: str = "postgresql+psycopg://jobpilot:jobpilot@localhost:5432/jobpilot"
    redis_url: str = "redis://localhost:6379/0"

    # Comma-separated Fernet keys. The first encrypts; all of them can decrypt (rotation).
    encryption_keys: SecretStr
    # Comma-separated. If set, only these addresses can sign up. Existing accounts are not affected.
    invited_emails: str = ""
    session_ttl_days: int = 14
    email_verification_ttl_hours: int = 48
    password_reset_ttl_minutes: int = 30

    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "./var/storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    # Credentials come from the standard AWS_* variables or an instance role.

    email_provider: Literal["smtp", "resend", "ses", "sendgrid", "file"] = "file"
    email_from: str = "JobPilot AI <no-reply@localhost>"
    email_outbox_path: str = "./var/outbox"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    resend_api_key: SecretStr | None = None
    # Signing secret of the Resend webhook. With it, delivered and bounced emails are recorded.
    resend_webhook_secret: SecretStr | None = None
    sendgrid_api_key: SecretStr | None = None
    ses_region: str | None = None  # credentials come from the standard AWS_* variables
    # Send over SMTP when the chosen provider refuses or cannot be reached.
    email_smtp_fallback: bool = False

    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-6"

    # Run background work at once in the same process, without a worker. For tests.
    tasks_eager: bool = False

    # Test only: replace a job platform's API address, as JSON: {"ashby": "http://localhost:9"}
    ats_api_overrides: dict[str, str] = {}
    # A job board checked more recently than this is not requested again.
    discovery_min_interval_minutes: int = 30

    # Local embedding model, about 80 MB, downloaded once. No text leaves the server.
    embeddings_enabled: bool = True
    embedding_model_path: str = "./var/models"
    # How many of a user's best jobs Claude reads in detail after scoring. 0 turns this off.
    ai_jobs_per_scoring: int = 10
    # Government sponsor registers are downloaded again after this many days.
    sponsor_registers_enabled: bool = True
    sponsor_register_max_age_days: int = 7

    # Browser for pages that need one. Empty path: the one that Playwright installed.
    browser_path: str | None = None
    browser_sandbox: bool = True
    # How long a form stays open while the user solves a CAPTCHA or enters a code.
    browser_wait_minutes: int = 30

    resume_max_bytes: int = 5 * 1024 * 1024
    resume_max_pages: int = 20
    resumes_per_user: int = 25
    pdf_font_dir: str = "/usr/share/fonts/truetype"

    @field_validator("frontend_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("encryption_keys")
    @classmethod
    def _valid_keys(cls, value: SecretStr) -> SecretStr:
        keys = [k.strip() for k in value.get_secret_value().split(",") if k.strip()]
        if not keys:
            raise ValueError("ENCRYPTION_KEYS must contain at least one Fernet key")
        for key in keys:
            try:
                Fernet(key)
            except ValueError as exc:
                raise ValueError("ENCRYPTION_KEYS contains an invalid Fernet key") from exc
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> "Settings":
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if (self.email_provider == "smtp" or self.email_smtp_fallback) and not self.smtp_host:
            raise ValueError("SMTP_HOST is required to send over SMTP")
        if self.email_provider == "resend" and not self.resend_api_key:
            raise ValueError("RESEND_API_KEY is required when EMAIL_PROVIDER=resend")
        if self.email_provider == "sendgrid" and not self.sendgrid_api_key:
            raise ValueError("SENDGRID_API_KEY is required when EMAIL_PROVIDER=sendgrid")
        if self.email_provider == "ses" and not self.ses_region:
            raise ValueError("SES_REGION is required when EMAIL_PROVIDER=ses")
        if self.ats_api_overrides and self.environment != "test":
            raise ValueError("ATS_API_OVERRIDES is for tests only")
        if self.environment == "production":
            if self.email_provider == "file":
                raise ValueError("EMAIL_PROVIDER=file writes to disk only; choose a real one")
            if not self.frontend_url.startswith("https://"):
                raise ValueError("FRONTEND_URL must use https in production")
            if self.trusted_proxy_hops < 1:
                # Otherwise all visitors would share one address, and one rate limit.
                raise ValueError("TRUSTED_PROXY_HOPS must be at least 1 in production")
            if self.tasks_eager or not self.browser_sandbox:
                raise ValueError("TASKS_EAGER and BROWSER_SANDBOX=false are for tests only")
            if "://jobpilot:jobpilot@" in self.database_url:
                raise ValueError("DATABASE_URL needs a password of its own in production")
        return self

    def may_sign_up(self, email: str) -> bool:
        invited = {e.strip().lower() for e in self.invited_emails.split(",") if e.strip()}
        return not invited or email.lower() in invited

    @property
    def cookie_secure(self) -> bool:
        return self.frontend_url.startswith("https://")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
