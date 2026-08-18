import asyncio
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from db.connection import SessionLocal
from db.models import Campaign, CampaignRecipient, EmailTemplate
from utils.gmail_utils import send_gmail_message
from utils.template_renderer import build_recipient_context, render_template
from utils.token_store import get_google_oauth_token, get_valid_access_token
from utils.whatsapp_client import bridge_send_message, bridge_status
from utils.contact_service import mark_contact_after_send

MAX_RECIPIENTS_PER_CAMPAIGN = 10
MAX_RECIPIENTS_PER_DAY = 10
WHATSAPP_SEND_DELAY_SEC = 3


def get_daily_quota(db: Session, user_id: int, sender: str, channel: str = "email") -> dict:
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today_start + timedelta(days=1)

    sender_col = Campaign.from_phone if channel == "whatsapp" else Campaign.from_email
    used = (
        db.query(func.count(CampaignRecipient.id))
        .join(Campaign)
        .filter(
            Campaign.user_id == user_id,
            Campaign.channel == channel,
            sender_col == sender,
            CampaignRecipient.status == "sent",
            CampaignRecipient.sent_at >= today_start,
            CampaignRecipient.sent_at < tomorrow,
        )
        .scalar()
        or 0
    )
    remaining = max(0, MAX_RECIPIENTS_PER_DAY - used)
    return {
        "limit": MAX_RECIPIENTS_PER_DAY,
        "used": used,
        "remaining": remaining,
        "resetAt": tomorrow.isoformat(),
        "channel": channel,
    }


async def _send_email_recipient(
    db: Session,
    campaign: Campaign,
    template: EmailTemplate,
    recipient: CampaignRecipient,
    access_token: str,
    from_email: str,
) -> None:
    context = build_recipient_context(
        recipient.email,
        recipient.name,
        recipient.company,
        recipient.custom_variables,
        recipient.phone,
    )
    subject = render_template(template.subject, context)
    body = render_template(template.body, context)
    await send_gmail_message(
        access_token=access_token,
        from_email=from_email,
        to_email=recipient.email,
        subject=subject,
        body=body,
        links=template.links,
        attachments=template.attachments,
    )


async def _send_whatsapp_recipient(
    user_id: int,
    template: EmailTemplate,
    recipient: CampaignRecipient,
) -> None:
    context = build_recipient_context(
        recipient.email,
        recipient.name,
        recipient.company,
        recipient.custom_variables,
        recipient.phone,
    )
    body = render_template(template.body, context)
    links = template.links
    if links:
        body = f"{body}\n\n" + "\n".join(links)
    await bridge_send_message(user_id, recipient.phone, body)


async def process_campaign(db: Session, campaign_id: int) -> None:
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.status not in ("active", "scheduled"):
        return

    if campaign.status == "scheduled":
        if campaign.scheduled_at and campaign.scheduled_at > datetime.utcnow():
            return
        campaign.status = "active"
        campaign.started_at = datetime.utcnow()
        db.commit()

    if campaign.status == "paused":
        return

    template = db.get(EmailTemplate, campaign.template_id)
    if not template:
        campaign.status = "failed"
        db.commit()
        return

    channel = getattr(campaign, "channel", None) or template.channel
    access_token = None
    from_email = None
    from_phone = None

    if channel == "email":
        oauth = get_google_oauth_token(db, campaign.user_id)
        if not oauth or not oauth.provider_email:
            campaign.status = "failed"
            db.commit()
            return
        from_email = oauth.provider_email
        campaign.from_email = from_email
        access_token = await get_valid_access_token(db, campaign.user_id)
    elif channel == "whatsapp":
        wa = get_whatsapp_token(db, campaign.user_id)
        status = await bridge_status(campaign.user_id)
        if not wa or not status.get("connected"):
            campaign.status = "failed"
            db.commit()
            return
        from_phone = status.get("phone") or wa.provider_email
        campaign.from_phone = from_phone
    else:
        campaign.status = "failed"
        db.commit()
        return

    pending = (
        db.query(CampaignRecipient)
        .filter(CampaignRecipient.campaign_id == campaign.id, CampaignRecipient.status == "pending")
        .order_by(CampaignRecipient.id)
        .all()
    )

    if not pending:
        if campaign.status == "active":
            campaign.status = "completed"
            campaign.completed_at = datetime.utcnow()
            db.commit()
        return

    sender = from_phone if channel == "whatsapp" else from_email
    delay = WHATSAPP_SEND_DELAY_SEC if channel == "whatsapp" else 1

    for recipient in pending:
        db.refresh(campaign)
        if campaign.status == "paused":
            break

        quota = get_daily_quota(db, campaign.user_id, sender, channel)
        if quota["remaining"] <= 0:
            recipient.error_message = "Daily send limit reached (10/day)."
            recipient.status = "failed"
            db.commit()
            continue

        try:
            if channel == "whatsapp":
                await _send_whatsapp_recipient(campaign.user_id, template, recipient)
            else:
                await _send_email_recipient(
                    db, campaign, template, recipient, access_token, from_email
                )
            recipient.status = "sent"
            recipient.sent_at = datetime.utcnow()
            recipient.error_message = None
            mark_contact_after_send(
                db,
                user_id=campaign.user_id,
                channel=channel,
                email=recipient.email,
                phone=recipient.phone,
                name=recipient.name,
                company=recipient.company,
                campaign_id=campaign.id,
                success=True,
            )
        except Exception as exc:
            recipient.status = "failed"
            recipient.error_message = str(exc)
            mark_contact_after_send(
                db,
                user_id=campaign.user_id,
                channel=channel,
                email=recipient.email,
                phone=recipient.phone,
                name=recipient.name,
                company=recipient.company,
                campaign_id=campaign.id,
                success=False,
            )

        db.commit()
        await asyncio.sleep(delay)

    db.refresh(campaign)
    remaining = (
        db.query(CampaignRecipient)
        .filter(CampaignRecipient.campaign_id == campaign.id, CampaignRecipient.status == "pending")
        .count()
    )
    if remaining == 0 and campaign.status == "active":
        campaign.status = "completed"
        campaign.completed_at = datetime.utcnow()
        db.commit()


def run_due_campaigns() -> None:
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        due = (
            db.query(Campaign)
            .filter(
                Campaign.status == "scheduled",
                Campaign.scheduled_at.isnot(None),
                Campaign.scheduled_at <= now,
            )
            .all()
        )
        for c in due:
            c.status = "active"
            c.started_at = now
        db.commit()

        active = db.query(Campaign).filter(Campaign.status == "active").all()
        for campaign in active:
            asyncio.run(process_campaign(db, campaign.id))
    finally:
        db.close()


def trigger_campaign_async(campaign_id: int) -> None:
    db = SessionLocal()
    try:
        asyncio.run(process_campaign(db, campaign_id))
    finally:
        db.close()
