import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from db.connection import get_db
from db.models import User
from utils.deps import get_current_user
from utils.whatsapp_client import bridge_configured, bridge_connect, bridge_disconnect, bridge_status
from utils.whatsapp_token_store import delete_whatsapp_token, get_whatsapp_token, save_whatsapp_token

router = APIRouter(prefix="/auth/whatsapp", tags=["whatsapp"])


def _sync_db_from_bridge(db: Session, user_id: int, data: dict) -> dict:
    phone = data.get("phone")
    status = data.get("status", "none")
    connected = bool(data.get("connected") or status == "ready")
    if connected and phone:
        save_whatsapp_token(db, user_id, phone, status="ready")
    elif status in ("none", "disconnected", "failed"):
        existing = get_whatsapp_token(db, user_id)
        if existing and not connected:
            existing.scopes = status
            db.commit()
    return {
        "connected": connected,
        "phone": phone,
        "status": status,
        "qr": data.get("qr") if status == "qr" else None,
        "syncing": bool(data.get("syncing") or status in ("authenticated", "initializing")),
        "hasStoredSession": data.get("hasStoredSession", False),
        "error": data.get("error"),
    }


@router.get("/status")
async def whatsapp_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not bridge_configured():
        raise HTTPException(status_code=503, detail="WhatsApp bridge is not configured.")
    try:
        data = await bridge_status(current_user.id)
    except httpx.HTTPError as exc:
        record = get_whatsapp_token(db, current_user.id)
        return {
            "connected": False,
            "phone": record.provider_email if record else None,
            "status": "bridge_offline",
            "qr": None,
            "error": str(exc),
        }
    return _sync_db_from_bridge(db, current_user.id, data)


@router.post("/connect")
async def whatsapp_connect(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not bridge_configured():
        raise HTTPException(status_code=503, detail="WhatsApp bridge is not configured.")
    try:
        data = await bridge_connect(current_user.id)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"WhatsApp bridge error: {exc}") from exc
    result = _sync_db_from_bridge(db, current_user.id, data)
    return result


@router.post("/disconnect")
async def whatsapp_disconnect(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if bridge_configured():
        try:
            await bridge_disconnect(current_user.id)
        except httpx.HTTPError:
            pass
    delete_whatsapp_token(db, current_user.id)
    return {"message": "WhatsApp disconnected"}
