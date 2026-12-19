"""Settings loaded from backend/.env (see backend/.env.example).

Single source of configuration; routes/services must not read os.environ directly.
Missing required values fail fast at import time.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


class Settings:
    mongo_url: str = os.environ["MONGO_URL"]
    db_name: str = os.environ["DB_NAME"]
    jwt_secret: str = os.environ["JWT_SECRET"]
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = os.environ["JWT_ISSUER"]
    jwt_audience: str = os.environ["JWT_AUDIENCE"]
    # USR-03: sessions expire. 8h covers one staff shift.
    access_token_minutes: int = int(os.environ["ACCESS_TOKEN_MINUTES"])
    # NFR-05 / TC-USR-04: brute-force throttle on login.
    login_rate_limit: str = os.environ["LOGIN_RATE_LIMIT"]
    # Public customer endpoints (no login): reads and order placement, per client IP.
    public_rate_limit: str = os.environ["PUBLIC_RATE_LIMIT"]
    order_rate_limit: str = os.environ["ORDER_RATE_LIMIT"]
    invalid_token_rate_limit: str = os.environ["INVALID_TOKEN_RATE_LIMIT"]
    # Group tables (CUS-10/11)
    group_max_pending: int = int(os.environ["GROUP_MAX_PENDING"])
    group_max_members: int = int(os.environ["GROUP_MAX_MEMBERS"])
    join_escalate_seconds: int = int(os.environ["JOIN_ESCALATE_SECONDS"])
    host_away_seconds: int = int(os.environ["HOST_AWAY_SECONDS"])
    bill_link_days: int = int(os.environ["BILL_LINK_DAYS"])
    # Mock UPI provider: webhook HMAC secret, and whether the dev-only mock payment page is served.
    mock_upi_webhook_secret: str = os.environ["MOCK_UPI_WEBHOOK_SECRET"]
    mock_upi_dev_page: bool = os.environ["MOCK_UPI_DEV_PAGE"].strip().lower() == "true"
    payment_provider: str = os.environ["PAYMENT_PROVIDER"].strip()  # "mock_upi" (dev only); a real provider in production
    # "production" turns on the startup guard below; anything else is development.
    app_env: str = os.environ["APP_ENV"].strip().lower()
    expiry_sweep_seconds: int = int(os.environ["EXPIRY_SWEEP_SECONDS"])
    # Base URL of the public customer web app; table QR codes encode {PUBLIC_WEB_URL}/r/<slug>?t=<token>.
    public_web_url: str = os.environ["PUBLIC_WEB_URL"].rstrip("/")
    # File storage (StorageProvider): "local" (dev) or "s3" (AWS S3 / R2 / MinIO).
    storage_backend: str = os.environ["STORAGE_BACKEND"]
    local_storage_dir: str = os.environ.get("LOCAL_STORAGE_DIR", "")
    s3_bucket: str = os.environ.get("S3_BUCKET", "")
    s3_endpoint_url: str = os.environ.get("S3_ENDPOINT_URL", "")
    s3_region: str = os.environ.get("S3_REGION", "")
    max_upload_bytes: int = int(os.environ["MAX_UPLOAD_BYTES"])
    # Exact browser origins allowed to call the API with credentials (comma-separated).
    cors_origins: list[str] = [o.strip() for o in os.environ["CORS_ORIGINS"].split(",") if o.strip()]
    # Secure flag on the session cookie. Keep "true"; browsers accept Secure cookies on http://localhost.
    cookie_secure: bool = os.environ["COOKIE_SECURE"].strip().lower() == "true"
    # S1 restaurant self sign-up: free trial length, sign-ups allowed per client IP (slowapi syntax).
    trial_days: int = int(os.environ["TRIAL_DAYS"])
    signup_rate_limit: str = os.environ["SIGNUP_RATE_LIMIT"]
    # Outgoing email (EmailProvider): "console" (dev: printed to the log) or "resend" (resend.com, needs a domain).
    email_provider: str = os.environ["EMAIL_PROVIDER"].strip().lower()
    email_from: str = os.environ["EMAIL_FROM"].strip()
    resend_api_key: str = os.environ.get("RESEND_API_KEY", "").strip()


PLACEHOLDER_MARKERS = ("change_me", "changeme", "placeholder", "secret", "example")


def is_placeholder(value: str) -> bool:
    v = value.strip().lower()
    return len(v) < 32 or any(m in v for m in PLACEHOLDER_MARKERS)


def production_problems(s) -> list[str]:
    """Why this configuration must not run in production (empty list = OK). Checked at startup."""
    if s.app_env != "production":
        return []
    problems = []
    if s.payment_provider == "mock_upi":
        problems.append("PAYMENT_PROVIDER is the mock UPI provider")
    if s.mock_upi_dev_page:
        problems.append("MOCK_UPI_DEV_PAGE is enabled")
    if is_placeholder(s.mock_upi_webhook_secret):
        problems.append("MOCK_UPI_WEBHOOK_SECRET (webhook secret) is a placeholder")
    if s.email_provider == "console":
        problems.append("EMAIL_PROVIDER is the console (dev) provider: verification emails would never be sent")
    if s.email_provider == "resend" and not s.resend_api_key:
        problems.append("RESEND_API_KEY is empty")
    if is_placeholder(s.jwt_secret):
        problems.append("JWT_SECRET (signing secret) is a placeholder")
    return problems


def assert_production_safe(s) -> None:
    problems = production_problems(s)
    if problems:
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))


settings = Settings()
