from datetime import datetime, timedelta

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from urllib.parse import quote

from db.connection import get_db
from db.models import User
from utils.deps import get_current_user
from utils.google_oauth import (
    FRONTEND_URL,
    GOOGLE_SCOPES,
    build_google_auth_url,
    exchange_code_for_tokens,
    fetch_google_email,
    google_oauth_configured,
    token_expires_at,
)
from utils.jwt_utils import SECRET_KEY, ALGORITHM
from utils.token_store import delete_google_oauth_token, get_google_oauth_token, save_google_oauth_token

router = APIRouter(prefix="/auth/google", tags=["google-oauth"])


def _encode_state(user_id: int) -> str:
    return jwt.encode(
        {
            "user_id": user_id,
            "purpose": "google_oauth",
            "exp": datetime.utcnow() + timedelta(minutes=10),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def _decode_state(state: str) -> int:
    try:
        payload = jwt.decode(state, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("purpose") != "google_oauth":
            raise ValueError("Invalid OAuth state")
        return int(payload["user_id"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid OAuth state") from exc


@router.get("/url")
def get_google_auth_url(current_user: User = Depends(get_current_user)):
    if not google_oauth_configured():
        raise HTTPException(
            status_code=503,
            detail="Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.",
        )

    state = _encode_state(current_user.id)
    return {"url": build_google_auth_url(state)}


@router.get("/callback")
async def google_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    if error:
        return RedirectResponse(f"{FRONTEND_URL}/verify-success?status=error")

    if not code or not state:
        return RedirectResponse(f"{FRONTEND_URL}/verify-success?status=error")

    try:
        user_id = _decode_state(state)
        tokens = await exchange_code_for_tokens(code)
        access_token = tokens["access_token"]
        refresh_token = tokens.get("refresh_token")
        provider_email = await fetch_google_email(access_token)

        save_google_oauth_token(
            db=db,
            user_id=user_id,
            provider_email=provider_email,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=token_expires_at(tokens.get("expires_in")),
            scopes=" ".join(GOOGLE_SCOPES),
        )
        return RedirectResponse(
            f"{FRONTEND_URL}/verify-success?email={quote(provider_email)}&status=success"
        )
    except Exception:
        return RedirectResponse(f"{FRONTEND_URL}/verify-success?status=error")


@router.get("/status")
def google_connection_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    record = get_google_oauth_token(db, current_user.id)
    if not record:
        return {"connected": False, "email": None}

    return {
        "connected": True,
        "email": record.provider_email,
        "scopes": record.scopes,
        "updatedAt": record.updated_at.isoformat() if record.updated_at else None,
    }


@router.post("/disconnect")
def disconnect_google_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    delete_google_oauth_token(db, current_user.id)
    return {"message": "Google account disconnected"}
