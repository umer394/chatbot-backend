"""Shared production settings from environment variables."""

import os


def is_production() -> bool:
    return os.getenv("ENVIRONMENT", "development").lower() == "production"


def cookie_secure() -> bool:
    raw = os.getenv("COOKIE_SECURE")
    if raw is not None:
        return raw.lower() in ("1", "true", "yes")
    return is_production()


def cors_origins() -> list[str]:
    origins: list[str] = []
    frontend = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")
    if frontend:
        origins.append(frontend)

    extra = os.getenv("CORS_ORIGINS", "")
    for item in extra.split(","):
        item = item.strip().rstrip("/")
        if item and item not in origins:
            origins.append(item)

    if not is_production() and "http://localhost:3000" not in origins:
        origins.append("http://localhost:3000")

    return origins
