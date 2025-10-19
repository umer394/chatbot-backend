# backend/utils/auth_utils.py
import bcrypt,secrets
from fastapi import Request
from typing import Optional
from db.connection import  db
from bson.objectid import ObjectId
import os

SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_id")

def verify_password(plain_password, hashed_password):
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def generate_user_id() -> str:
    """6-character uppercase hex ID"""
    return secrets.token_hex(3).upper()



def get_current_user_from_request(request: Request) -> Optional[dict]:
    cookie = request.cookies.get(SESSION_COOKIE_NAME) or request.headers.get("cookie")
    # cookie might be full cookie header; try parse simple case
    session_id = None
    if cookie and "=" in cookie and SESSION_COOKIE_NAME in cookie:
        # parse "session_id=XXX; other=..."
        parts = cookie.split(";")
        for p in parts:
            p = p.strip()
            if p.startswith(SESSION_COOKIE_NAME + "="):
                session_id = p.split("=", 1)[1]
                break
    elif cookie:
        session_id = cookie

    if not session_id:
        return None
    sess = get_session(session_id)
    if not sess:
        return None
    user = users_col.find_one({"_id": ObjectId(sess["user_id"])}, {"gmail.refresh_token_encrypted": 0})
    if not user:
        return None
    # normalize id
    user["id"] = str(user["_id"])
    user.pop("_id", None)
    return user
