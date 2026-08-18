from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from db.connection import get_db
from db.models import Contact, User
from models.contact_models import ContactBulkCreate, ContactCreate, ContactUpdate
from utils.contact_service import (
    backfill_contacts_from_recipients,
    bulk_upsert_contacts,
    get_dashboard_stats,
    list_contacts_query,
    normalize_contact_value,
    validate_contact_value,
)
from utils.deps import get_current_user

router = APIRouter(prefix="/contacts", tags=["contacts"])


def _serialize_contact(contact: Contact) -> dict:
    return {
        "id": contact.id,
        "channel": contact.channel,
        "contactValue": contact.contact_value,
        "businessName": contact.business_name,
        "status": contact.status,
        "lastCampaignId": contact.last_campaign_id,
        "lastSentAt": contact.last_sent_at.isoformat() if contact.last_sent_at else None,
        "createdAt": contact.created_at.isoformat() if contact.created_at else None,
        "updatedAt": contact.updated_at.isoformat() if contact.updated_at else None,
    }


@router.get("/stats")
def contact_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    backfill_contacts_from_recipients(db, current_user.id)
    db.commit()
    return get_dashboard_stats(db, current_user.id)


@router.get("/")
def list_contacts(
    channel: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="page_size"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    backfill_contacts_from_recipients(db, current_user.id)
    db.commit()

    query = list_contacts_query(
        db,
        current_user.id,
        channel=channel,
        status=status,
        search=search,
    )
    total = query.count()
    contacts = query.offset((page - 1) * page_size).limit(page_size).all()

    return {
        "contacts": [_serialize_contact(c) for c in contacts],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "totalPages": max(1, (total + page_size - 1) // page_size),
    }


@router.post("/")
def create_contact(
    payload: ContactCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    error = validate_contact_value(payload.channel, payload.contactValue)
    if error:
        raise HTTPException(status_code=400, detail=error)

    contact_value = normalize_contact_value(payload.channel, payload.contactValue)
    existing = (
        db.query(Contact)
        .filter(
            Contact.user_id == current_user.id,
            Contact.channel == payload.channel,
            Contact.contact_value == contact_value,
        )
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Contact already exists.")

    contact = Contact(
        user_id=current_user.id,
        channel=payload.channel,
        contact_value=contact_value,
        business_name=(payload.businessName or "").strip(),
        status="pending",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return {"contact": _serialize_contact(contact)}


@router.post("/bulk")
def bulk_create_contacts(
    payload: ContactBulkCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = bulk_upsert_contacts(
        db,
        current_user.id,
        [item.model_dump() for item in payload.contacts],
    )
    db.commit()
    if result["errors"] and result["created"] == 0 and result["updated"] == 0:
        raise HTTPException(status_code=400, detail="; ".join(result["errors"][:5]))
    return result


@router.put("/{contact_id}")
def update_contact(
    contact_id: int,
    payload: ContactUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    contact = db.get(Contact, contact_id)
    if not contact or contact.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Contact not found.")

    if payload.businessName is not None:
        contact.business_name = payload.businessName.strip()

    if payload.status is not None:
        if payload.status == "pending" and contact.status == "sent":
            raise HTTPException(status_code=400, detail="Cannot revert a sent contact to pending.")
        contact.status = payload.status

    contact.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(contact)
    return {"contact": _serialize_contact(contact)}


@router.delete("/{contact_id}")
def delete_contact(
    contact_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    contact = db.get(Contact, contact_id)
    if not contact or contact.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Contact not found.")
    db.delete(contact)
    db.commit()
    return {"message": "Contact deleted."}
