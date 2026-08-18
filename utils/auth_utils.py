import os
import secrets
from datetime import datetime
from typing import Optional

import bcrypt
from fastapi import Request
from sqlalchemy.orm import Session

from db.models import Session as UserSession
from db.models import User

SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_id")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def generate_user_id() -> str:
    """6-character uppercase hex ID."""
    return secrets.token_hex(3).upper()


def get_session(db: Session, session_id: str) -> Optional[UserSession]:
    session = db.get(UserSession, session_id)
    if not session or session.expires_at <= datetime.utcnow():
        return None
    return session


def get_current_user_from_request(request: Request, db: Session) -> Optional[dict]:
    cookie = request.cookies.get(SESSION_COOKIE_NAME) or request.headers.get("cookie")
    session_id = None

    if cookie and "=" in cookie and SESSION_COOKIE_NAME in cookie:
        parts = cookie.split(";")
        for part in parts:
            part = part.strip()
            if part.startswith(SESSION_COOKIE_NAME + "="):
                session_id = part.split("=", 1)[1]
                break
    elif cookie:
        session_id = cookie

    if not session_id:
        return None

    session = get_session(db, session_id)
    if not session:
        return None

    user = db.get(User, session.user_id)
    if not user:
        return None

    return {
        "id": str(user.id),
        "userId": user.user_id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "createdAt": user.created_at.isoformat(),
    }
