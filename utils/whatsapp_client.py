import os
from typing import Any

import httpx

BRIDGE_URL = os.getenv("WHATSAPP_BRIDGE_URL", "http://127.0.0.1:3001")
BRIDGE_SECRET = os.getenv("WHATSAPP_BRIDGE_SECRET", "dev-bridge-secret")
TIMEOUT = 30.0


def _headers() -> dict[str, str]:
    return {"X-Bridge-Secret": BRIDGE_SECRET, "Content-Type": "application/json"}


async def bridge_connect(user_id: int) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.post(f"{BRIDGE_URL}/session/{user_id}/connect", headers=_headers())
        resp.raise_for_status()
        return resp.json()


async def bridge_status(user_id: int) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.get(f"{BRIDGE_URL}/session/{user_id}/status", headers=_headers())
        resp.raise_for_status()
        return resp.json()


async def bridge_disconnect(user_id: int) -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.post(f"{BRIDGE_URL}/session/{user_id}/disconnect", headers=_headers())
        resp.raise_for_status()


async def bridge_send_message(user_id: int, phone: str, message: str) -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.post(
            f"{BRIDGE_URL}/session/{user_id}/send",
            headers=_headers(),
            json={"phone": phone, "message": message},
        )
        resp.raise_for_status()


def bridge_configured() -> bool:
    return bool(BRIDGE_URL)
