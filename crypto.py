import os
from functools import lru_cache

from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()


@lru_cache
def _get_fernet() -> Fernet:
    key = os.getenv("FERNET_KEY")
    if not key:
        raise RuntimeError("FERNET_KEY missing in .env")
    return Fernet(key.encode())


def encrypt_token(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()


def decrypt_token(cipher: str) -> str:
    return _get_fernet().decrypt(cipher.encode()).decode()
