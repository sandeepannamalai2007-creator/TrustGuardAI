import os
import urllib.parse
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "TrustGuard AI"
    VERSION: str = "2.0"
    ENV: str = os.environ.get("TRUSTGUARD_ENV", "development")

    # Security / Auth
    JWT_SECRET_KEY: str = os.environ.get("TRUSTGUARD_JWT_SECRET", "super-secret-trustguard-key-change-in-production")
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ADMIN_PIN: str = os.environ.get("TRUSTGUARD_ADMIN_PIN", "1234")

    # Database & Redis
    DATABASE_URL: str = os.environ.get("DATABASE_URL", "")
    REDIS_HOST: str = os.environ.get("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.environ.get("REDIS_PORT", "6379"))
    REDIS_USERNAME: str = os.environ.get("REDIS_USERNAME", "")
    REDIS_PASSWORD: str = os.environ.get("REDIS_PASSWORD", "")
    REDIS_SSL: bool = os.environ.get("REDIS_SSL", "false").lower() == "true"
    REDIS_SSL_CERT_REQS: str = os.environ.get("REDIS_SSL_CERT_REQS", "required")
    REDIS_SSL_CA_CERTS: str | None = os.environ.get("REDIS_SSL_CA_CERTS", None)
    REDIS_DB: int = int(os.environ.get("REDIS_DB", "0"))
    REDIS_TIMEOUT: float = float(os.environ.get("REDIS_TIMEOUT", "2.0"))

    def get_redis_url(self) -> str:
        """Construct a Redis URL with optional TLS and URL-encoded credentials."""
        scheme = "rediss" if self.REDIS_SSL else "redis"
        auth = ""
        if self.REDIS_USERNAME and self.REDIS_PASSWORD:
            auth = f"{urllib.parse.quote(self.REDIS_USERNAME, safe='')}:{urllib.parse.quote(self.REDIS_PASSWORD, safe='')}@"
        elif self.REDIS_PASSWORD:
            auth = f":{urllib.parse.quote(self.REDIS_PASSWORD, safe='')}@"

        query_params = {}
        if self.REDIS_SSL:
            query_params["ssl_cert_reqs"] = self.REDIS_SSL_CERT_REQS
            if self.REDIS_SSL_CA_CERTS:
                query_params["ssl_ca_certs"] = self.REDIS_SSL_CA_CERTS

        query_str = f"?{urllib.parse.urlencode(query_params)}" if query_params else ""
        return f"{scheme}://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}{query_str}"

    # Rate Limiting & Security
    # Includes common VS Code Live Server defaults so the frontend can call
    # the local API during development without CORS failures.
    ALLOWED_ORIGINS: Annotated[list[str], NoDecode] = [
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "http://localhost:5501",
        "http://127.0.0.1:5501",
        "null"
    ]
    RATE_LIMIT_START: str = "15/minute"
    RATE_LIMIT_FEATURES: str = "60/minute"
    RATE_LIMIT_HISTORY: str = "10/minute"
    RATE_LIMIT_AUTH: str = "5/minute"
    RATE_LIMIT_ADMIN_OVERRIDE: str = "10/minute"
    RATE_LIMIT_EXPORT: str = "5/minute"
    TRUSTED_PROXIES: Annotated[list[str], NoDecode] = ["127.0.0.1", "::1"]
    # Header a trusted edge proxy sets to the real client IP and clients can't spoof
    # (Render/Cloudflare: True-Client-IP). Empty = use X-Forwarded-For (rightmost untrusted hop).
    CLIENT_IP_HEADER: str = os.environ.get("TRUSTGUARD_CLIENT_IP_HEADER", "")
    ENABLE_HTTPS_REDIRECT: bool = os.environ.get("ENABLE_HTTPS_REDIRECT", "false").lower() == "true"
    # Explicit opt-out for production-mode runs without TLS (local Docker smoke tests,
    # or TLS terminated by a reverse proxy in front of the container).
    ALLOW_INSECURE_HTTP: bool = os.environ.get("ALLOW_INSECURE_HTTP", "false").lower() == "true"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @field_validator("ALLOWED_ORIGINS", "TRUSTED_PROXIES", mode="before")
    @classmethod
    def _split_list(cls, value):
        """Accept comma-separated env values (as in .env.example / CI) as well as JSON lists."""
        if isinstance(value, str):
            value = value.strip()
            if value.startswith("["):
                import json
                return json.loads(value)
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


settings = Settings()


def validate_production_config(settings_obj: Settings | None = None) -> bool:
    s = settings_obj or settings
    if s.ENV.lower() != "production":
        return True

    errors = []
    if not s.JWT_SECRET_KEY or s.JWT_SECRET_KEY == "super-secret-trustguard-key-change-in-production" or len(s.JWT_SECRET_KEY) < 32:
        errors.append("Production requires a strong TRUSTGUARD_JWT_SECRET (min 32 characters, non-default).")
    if not s.ADMIN_PIN or s.ADMIN_PIN == "1234" or len(s.ADMIN_PIN) < 6:
        errors.append("Production requires a strong TRUSTGUARD_ADMIN_PIN (min 6 characters, non-default '1234').")
    if not s.DATABASE_URL:
        errors.append("Production requires a non-empty DATABASE_URL.")
    if "null" in s.ALLOWED_ORIGINS or "*" in s.ALLOWED_ORIGINS:
        errors.append("Production ALLOWED_ORIGINS cannot contain 'null' or '*'. Must specify explicit production domain.")
    if not s.ENABLE_HTTPS_REDIRECT and not s.ALLOW_INSECURE_HTTP:
        errors.append("Production requires ENABLE_HTTPS_REDIRECT=True (or ALLOW_INSECURE_HTTP=true when TLS is terminated upstream).")
    if not s.REDIS_HOST:
        errors.append("Production requires REDIS_HOST to be configured.")
    if not s.REDIS_PASSWORD:
        errors.append("Production requires REDIS_PASSWORD (unauthenticated Redis is forbidden in production).")
    if s.REDIS_SSL and s.REDIS_SSL_CERT_REQS.lower() == "none":
        errors.append("Production Redis with TLS cannot disable certificate verification (REDIS_SSL_CERT_REQS cannot be 'none').")
    if s.REDIS_SSL_CA_CERTS and not os.path.exists(s.REDIS_SSL_CA_CERTS):
        errors.append(f"Configured REDIS_SSL_CA_CERTS file not found: {s.REDIS_SSL_CA_CERTS}")

    try:
        import redis
        redis.Redis.from_url(s.get_redis_url(), socket_timeout=s.REDIS_TIMEOUT, socket_connect_timeout=s.REDIS_TIMEOUT).ping()
    except Exception as e:  # noqa: BLE001
        errors.append(f"Production Redis connection/auth check failed: {e}")

    if errors:
        raise RuntimeError("PRODUCTION SECURITY CONFIGURATION FAILURE:\n" + "\n".join(f" - {err}" for err in errors))
    return True
