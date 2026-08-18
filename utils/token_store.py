from datetime import datetime, timedelta
from typing import TypedDict

from sqlalchemy.orm import Session

from crypto import decrypt_token, encrypt_token
from db.models import UserOAuthToken
from utils.google_oauth import refresh_access_token

GOOGLE_PROVIDER = "google"


class CachedAccessToken(TypedDict):
    access_token: str
    expires_at: datetime | None


_access_token_cache: dict[int, CachedAccessToken] = {}


def cache_access_token(user_id: int, access_token: str, expires_at: datetime | None) -> None:
    _access_token_cache[user_id] = {
        "access_token": access_token,
        "expires_at": expires_at,
    }


def clear_access_token_cache(user_id: int) -> None:
    _access_token_cache.pop(user_id, None)


def get_google_oauth_token(db: Session, user_id: int) -> UserOAuthToken | None:
    return (
        db.query(UserOAuthToken)
        .filter(UserOAuthToken.user_id == user_id, UserOAuthToken.provider == GOOGLE_PROVIDER)
        .first()
    )


def save_google_oauth_token(
    db: Session,
    user_id: int,
    provider_email: str,
    access_token: str,
    refresh_token: str | None,
    expires_at: datetime | None,
    scopes: str,
) -> UserOAuthToken:
    record = get_google_oauth_token(db, user_id)
    if not record:
        record = UserOAuthToken(user_id=user_id, provider=GOOGLE_PROVIDER)
        db.add(record)

    record.provider_email = provider_email
    record.access_token_encrypted = encrypt_token(access_token)
    if refresh_token:
        record.refresh_token_encrypted = encrypt_token(refresh_token)
    record.token_expires_at = expires_at
    record.scopes = scopes
    record.updated_at = datetime.utcnow()

    db.commit()
    db.refresh(record)
    cache_access_token(user_id, access_token, expires_at)
    return record


def delete_google_oauth_token(db: Session, user_id: int) -> None:
    record = get_google_oauth_token(db, user_id)
    if record:
        db.delete(record)
        db.commit()
    clear_access_token_cache(user_id)


async def get_valid_access_token(db: Session, user_id: int) -> str:
    record = get_google_oauth_token(db, user_id)
    if not record or not record.access_token_encrypted:
        raise ValueError("No Google account connected")

    cached = _access_token_cache.get(user_id)
    if cached and cached["expires_at"] and cached["expires_at"] > datetime.utcnow():
        return cached["access_token"]

    if record.token_expires_at and record.token_expires_at > datetime.utcnow():
        access_token = decrypt_token(record.access_token_encrypted)
        cache_access_token(user_id, access_token, record.token_expires_at)
        return access_token

    if not record.refresh_token_encrypted:
        raise ValueError("Google session expired. Please reconnect your account.")

    refresh_token = decrypt_token(record.refresh_token_encrypted)
    refreshed = await refresh_access_token(refresh_token)
    access_token = refreshed["access_token"]
    expires_at = None
    if refreshed.get("expires_in"):
        expires_at = datetime.utcnow() + timedelta(seconds=int(refreshed["expires_in"]))

    record.access_token_encrypted = encrypt_token(access_token)
    record.token_expires_at = expires_at
    record.updated_at = datetime.utcnow()
    db.commit()

    cache_access_token(user_id, access_token, expires_at)
    return access_token
