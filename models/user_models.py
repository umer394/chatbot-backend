# backend/models/user_model.py
from pydantic import BaseModel,EmailStr

class UserLogin(BaseModel):
    email: str
    password: str

class UserSignup(BaseModel):
    name: str
    email: EmailStr
    password: str
    confirmPassword: str
