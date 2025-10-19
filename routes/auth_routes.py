# backend/routes/auth_routes.py
from fastapi import APIRouter, HTTPException, Response

from models.user_models import UserLogin
from utils.jwt_utils import create_access_token
from utils.auth_utils import verify_password
import json
from models.user_models import UserSignup
from utils.auth_utils import hash_password, generate_user_id
from datetime import datetime
router = APIRouter()    
from db.connection import db

@router.post("/login")
def login_user(user: UserLogin, response: Response):
    found_user = db.users.find_one({"email": {"$regex": f"^{user.email}$", "$options": "i"}})

    if not found_user:
        raise HTTPException(status_code=401, detail="User not found")

    is_valid = verify_password(user.password, found_user["password"])
    if not is_valid:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token_data = {
        "userId": str(found_user.get("userId")),
        "name": found_user["name"],
        "email": found_user["email"],
        "role": found_user.get("role", "user"),
    }

    token = create_access_token(token_data)
    
    response.set_cookie(
        key="token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=False,
        path="/",
        max_age=3600,
    )
    return {"message": "Login successful", "user": token_data, "token": token}

@router.post("/signup")
def signup_user(user: UserSignup):
    # 1️⃣ Validate passwords
    if user.password != user.confirmPassword:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    # 2️⃣ Check existing user
    existing = db.users.find_one({"email": user.email})
    if existing:
        raise HTTPException(status_code=409, detail="User already exists")

    # 3️⃣ Generate unique userId
    user_id = generate_user_id()
    while db.users.find_one({"userId": user_id}):
        user_id = generate_user_id()

    # 4️⃣ Hash password
    hashed_pw = hash_password(user.password)

    # 5️⃣ Create user document
    new_user = {
        "userId": user_id,
        "name": user.name,
        "email": user.email,
        "password": hashed_pw,
        "role": "user",
        "createdAt": datetime.utcnow(),
    }

    db.users.insert_one(new_user)

    # 6️⃣ Prepare safe response
    response_user = {
        "userId": new_user["userId"],
        "name": new_user["name"],
        "email": new_user["email"],
        "role": new_user["role"],
        "createdAt": new_user["createdAt"],
    }

    return {"message": "User registered successfully", "user": response_user}


@router.post("/logout")
def logout_user(response: Response):
    # Cookie expire karna (delete)
    response.delete_cookie(
        key="token",
        path="/",  # Must match the path used when setting the cookie
        samesite="lax"  # Must match the samesite used when setting the cookie
    )

    return {"message": "Logged out successfully"}
