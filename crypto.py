# app/crypto.py
import os
from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()
FERNET_KEY = os.getenv("FERNET_KEY")
if not FERNET_KEY:
    raise RuntimeError("FERNET_KEY missing in env")

f = Fernet(FERNET_KEY.encode())

def encrypt_token(plain: str) -> str:
    return f.encrypt(plain.encode()).decode()

def decrypt_token(cipher: str) -> str:
    return f.decrypt(cipher.encode()).decode()
