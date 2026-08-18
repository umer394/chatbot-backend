from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from db.connection import get_db
from db.models import User
from models.user_models import UserLogin, UserSignup
from utils.app_settings import cookie_secure
from utils.auth_utils import generate_user_id, hash_password, verify_password
from utils.jwt_utils import create_access_token

router = APIRouter()


@router.post("/login")
def login_user(user: UserLogin, response: Response, db: Session = Depends(get_db)):
    found_user = (
        db.query(User)
        .filter(func.lower(User.email) == user.email.lower())
        .first()
    )

    if not found_user:
        raise HTTPException(status_code=401, detail="User not found")

    if not verify_password(user.password, found_user.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token_data = {
        "userId": found_user.user_id,
        "name": found_user.name,
        "email": found_user.email,
        "role": found_user.role,
    }

    token = create_access_token(token_data)

    response.set_cookie(
        key="token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=cookie_secure(),
        path="/",
        max_age=3600,
    )
    return {"message": "Login successful", "user": token_data, "token": token}


@router.post("/signup")
def signup_user(user: UserSignup, db: Session = Depends(get_db)):
    if user.password != user.confirmPassword:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    existing = db.query(User).filter(func.lower(User.email) == user.email.lower()).first()
    if existing:
        raise HTTPException(status_code=409, detail="User already exists")

    user_id = generate_user_id()
    while db.query(User).filter(User.user_id == user_id).first():
        user_id = generate_user_id()

    new_user = User(
        user_id=user_id,
        name=user.name,
        email=user.email.lower(),
        password=hash_password(user.password),
        role="user",
        created_at=datetime.utcnow(),
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    response_user = {
        "userId": new_user.user_id,
        "name": new_user.name,
        "email": new_user.email,
        "role": new_user.role,
        "createdAt": new_user.created_at.isoformat(),
    }

    return {"message": "User registered successfully", "user": response_user}


@router.post("/logout")
def logout_user(response: Response):
    response.delete_cookie(
        key="token",
        path="/",
        samesite="lax",
        secure=cookie_secure(),
    )

    return {"message": "Logged out successfully"}
