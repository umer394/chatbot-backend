import re
from datetime import datetime

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from db.models import Campaign, CampaignRecipient, Contact
from utils.template_renderer import normalize_phone

EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def normalize_contact_value(channel: str, value: str) -> str:
    raw = (value or "").strip()
    if channel == "whatsapp":
        return normalize_phone(raw)
    return raw.lower()


def validate_contact_value(channel: str, value: str) -> str | None:
    normalized = normalize_contact_value(channel, value)
    if not normalized:
        return "Contact value is required."
    if channel == "email":
        if not EMAIL_RE.match(normalized):
            return "Invalid email address."
    elif channel == "whatsapp":
        digits = re.sub(r"\D", "", normalized)
        if len(digits) < 7 or len(digits) > 15:
            return "Invalid phone number."
    else:
        return "Unsupported channel."
    return None


def business_name_from_recipient(name: str, company: str) -> str:
    company = (company or "").strip()
    name = (name or "").strip()
    return company or name


def upsert_contact_from_recipient(
    db: Session,
    *,
    user_id: int,
    channel: str,
    email: str = "",
    phone: str = "",
    name: str = "",
    company: str = "",
    campaign_id: int | None = None,
) -> Contact:
    contact_value = normalize_contact_value(channel, email if channel == "email" else phone)
    business_name = business_name_from_recipient(name, company)

    contact = (
        db.query(Contact)
        .filter(
            Contact.user_id == user_id,
            Contact.channel == channel,
            Contact.contact_value == contact_value,
        )
        .first()
    )

    if contact:
        if business_name and not contact.business_name:
            contact.business_name = business_name
        elif business_name and contact.business_name != business_name:
            contact.business_name = business_name
        if campaign_id:
            contact.last_campaign_id = campaign_id
        if contact.status != "sent":
            contact.status = "pending"
        contact.updated_at = datetime.utcnow()
        return contact

    contact = Contact(
        user_id=user_id,
        channel=channel,
        contact_value=contact_value,
        business_name=business_name,
        status="pending",
        last_campaign_id=campaign_id,
    )
    db.add(contact)
    return contact


def sync_campaign_recipients_to_contacts(db: Session, campaign: Campaign) -> None:
    recipients = campaign.recipients
    if not recipients:
        recipients = (
            db.query(CampaignRecipient)
            .filter(CampaignRecipient.campaign_id == campaign.id)
            .all()
        )
    for recipient in recipients:
        upsert_contact_from_recipient(
            db,
            user_id=campaign.user_id,
            channel=campaign.channel,
            email=recipient.email,
            phone=recipient.phone,
            name=recipient.name,
            company=recipient.company,
            campaign_id=campaign.id,
        )


def mark_contact_after_send(
    db: Session,
    *,
    user_id: int,
    channel: str,
    email: str = "",
    phone: str = "",
    name: str = "",
    company: str = "",
    campaign_id: int,
    success: bool,
) -> None:
    contact_value = normalize_contact_value(channel, email if channel == "email" else phone)
    if not contact_value:
        return

    contact = (
        db.query(Contact)
        .filter(
            Contact.user_id == user_id,
            Contact.channel == channel,
            Contact.contact_value == contact_value,
        )
        .first()
    )

    if not contact:
        contact = upsert_contact_from_recipient(
            db,
            user_id=user_id,
            channel=channel,
            email=email,
            phone=phone,
            name=name,
            company=company,
            campaign_id=campaign_id,
        )

    contact.last_campaign_id = campaign_id
    contact.updated_at = datetime.utcnow()

    if success:
        contact.status = "sent"
        contact.last_sent_at = datetime.utcnow()
    elif contact.status != "sent":
        contact.status = "failed"


def get_contact_stats(db: Session, user_id: int) -> dict:
    rows = (
        db.query(Contact.channel, Contact.status, func.count(Contact.id))
        .filter(Contact.user_id == user_id)
        .group_by(Contact.channel, Contact.status)
        .all()
    )

    def empty():
        return {"total": 0, "pending": 0, "sent": 0, "failed": 0}

    email = empty()
    whatsapp = empty()
    overall = empty()

    for channel, status, count in rows:
        bucket = email if channel == "email" else whatsapp if channel == "whatsapp" else None
        if bucket is None:
            continue
        bucket["total"] += count
        overall["total"] += count
        if status in bucket:
            bucket[status] += count
            overall[status] += count

    return {"email": email, "whatsapp": whatsapp, "total": overall}


def get_campaign_stats(db: Session, user_id: int) -> dict:
    rows = (
        db.query(Campaign.channel, Campaign.status, func.count(Campaign.id))
        .filter(Campaign.user_id == user_id)
        .group_by(Campaign.channel, Campaign.status)
        .all()
    )

    def empty():
        return {
            "total": 0,
            "active": 0,
            "scheduled": 0,
            "paused": 0,
            "completed": 0,
            "failed": 0,
        }

    email = empty()
    whatsapp = empty()
    overall = empty()

    for channel, status, count in rows:
        bucket = email if channel == "email" else whatsapp if channel == "whatsapp" else None
        if bucket is None:
            continue
        bucket["total"] += count
        overall["total"] += count
        if status in bucket:
            bucket[status] += count
            overall[status] += count

    return {"email": email, "whatsapp": whatsapp, "total": overall}


def get_dashboard_stats(db: Session, user_id: int) -> dict:
    return {
        "contacts": get_contact_stats(db, user_id),
        "campaigns": get_campaign_stats(db, user_id),
    }


def list_contacts_query(
    db: Session,
    user_id: int,
    *,
    channel: str | None = None,
    status: str | None = None,
    search: str | None = None,
):
    query = db.query(Contact).filter(Contact.user_id == user_id)

    if channel and channel in ("email", "whatsapp"):
        query = query.filter(Contact.channel == channel)

    if status and status in ("pending", "sent", "failed"):
        query = query.filter(Contact.status == status)

    if search:
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Contact.contact_value).like(term),
                func.lower(Contact.business_name).like(term),
            )
        )

    return query.order_by(Contact.updated_at.desc(), Contact.id.desc())


def backfill_contacts_from_recipients(db: Session, user_id: int) -> None:
    """Populate contacts from historical campaign recipients (idempotent)."""
    rows = (
        db.query(CampaignRecipient, Campaign)
        .join(Campaign, CampaignRecipient.campaign_id == Campaign.id)
        .filter(Campaign.user_id == user_id)
        .order_by(CampaignRecipient.id)
        .all()
    )

    for recipient, campaign in rows:
        contact_value = normalize_contact_value(
            campaign.channel,
            recipient.email if campaign.channel == "email" else recipient.phone,
        )
        if not contact_value:
            continue

        contact = (
            db.query(Contact)
            .filter(
                Contact.user_id == user_id,
                Contact.channel == campaign.channel,
                Contact.contact_value == contact_value,
            )
            .first()
        )

        business_name = business_name_from_recipient(recipient.name, recipient.company)
        sent = recipient.status == "sent"

        if contact:
            if business_name and not contact.business_name:
                contact.business_name = business_name
            if sent:
                contact.status = "sent"
                contact.last_sent_at = recipient.sent_at or contact.last_sent_at
                contact.last_campaign_id = campaign.id
            elif contact.status != "sent" and recipient.status == "failed":
                contact.status = "failed"
            continue

        db.add(
            Contact(
                user_id=user_id,
                channel=campaign.channel,
                contact_value=contact_value,
                business_name=business_name,
                status="sent" if sent else ("failed" if recipient.status == "failed" else "pending"),
                last_campaign_id=campaign.id if sent else None,
                last_sent_at=recipient.sent_at if sent else None,
            )
        )


def bulk_upsert_contacts(
    db: Session,
    user_id: int,
    items: list[dict],
) -> dict:
    created = 0
    updated = 0
    skipped = 0
    errors: list[str] = []

    for index, item in enumerate(items, start=1):
        channel = item.get("channel", "")
        raw_value = (item.get("contactValue") or "").strip()
        business_name = (item.get("businessName") or "").strip()

        if not raw_value:
            skipped += 1
            continue

        error = validate_contact_value(channel, raw_value)
        if error:
            errors.append(f"Row {index}: {error} ({raw_value})")
            continue

        contact_value = normalize_contact_value(channel, raw_value)
        contact = (
            db.query(Contact)
            .filter(
                Contact.user_id == user_id,
                Contact.channel == channel,
                Contact.contact_value == contact_value,
            )
            .first()
        )

        if contact:
            if business_name:
                contact.business_name = business_name
            contact.updated_at = datetime.utcnow()
            updated += 1
        else:
            db.add(
                Contact(
                    user_id=user_id,
                    channel=channel,
                    contact_value=contact_value,
                    business_name=business_name,
                    status="pending",
                )
            )
            created += 1

    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}
