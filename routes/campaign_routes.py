import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from db.connection import get_db
from db.models import Campaign, CampaignRecipient, EmailTemplate, User
from models.campaign_models import CampaignCreate, CampaignUpdate, TemplateCreate
from utils.campaign_service import (
    MAX_RECIPIENTS_PER_CAMPAIGN,
    get_daily_quota,
    trigger_campaign_async,
)
from utils.contact_service import sync_campaign_recipients_to_contacts
from utils.deps import get_current_user
from utils.template_renderer import extract_variables, normalize_phone, validate_recipients_for_template
from utils.token_store import get_google_oauth_token
from utils.whatsapp_token_store import get_whatsapp_token

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _to_utc_naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _serialize_template(t: EmailTemplate) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "channel": t.channel,
        "templateType": getattr(t, "template_type", None) or "simple",
        "subject": t.subject,
        "body": t.body,
        "links": t.links,
        "attachments": t.attachments,
        "variables": t.variables,
        "createdAt": t.created_at.isoformat(),
        "updatedAt": t.updated_at.isoformat(),
    }


def _recipient_counts(db: Session, campaign_ids: list[int]) -> dict[int, dict]:
    if not campaign_ids:
        return {}
    rows = (
        db.query(
            CampaignRecipient.campaign_id,
            CampaignRecipient.status,
            func.count(CampaignRecipient.id),
        )
        .filter(CampaignRecipient.campaign_id.in_(campaign_ids))
        .group_by(CampaignRecipient.campaign_id, CampaignRecipient.status)
        .all()
    )
    result: dict[int, dict] = {cid: {"total": 0, "sent": 0, "failed": 0} for cid in campaign_ids}
    for campaign_id, status, count in rows:
        result[campaign_id]["total"] += count
        if status == "sent":
            result[campaign_id]["sent"] += count
        elif status == "failed":
            result[campaign_id]["failed"] += count
    return result


def _serialize_campaign(
    c: Campaign,
    db: Session,
    *,
    include_recipients: bool = True,
    counts: dict | None = None,
    template_name: str | None = None,
) -> dict:
    channel = getattr(c, "channel", None) or "email"
    if counts is None:
        counts = _recipient_counts(db, [c.id]).get(c.id, {"total": 0, "sent": 0, "failed": 0})
    if template_name is None:
        template = db.get(EmailTemplate, c.template_id)
        template_name = template.name if template else None

    payload = {
        "id": c.id,
        "name": c.name,
        "channel": channel,
        "templateId": c.template_id,
        "templateName": template_name,
        "status": c.status,
        "scheduledAt": c.scheduled_at.isoformat() if c.scheduled_at else None,
        "startedAt": c.started_at.isoformat() if c.started_at else None,
        "completedAt": c.completed_at.isoformat() if c.completed_at else None,
        "fromEmail": c.from_email,
        "fromPhone": getattr(c, "from_phone", None),
        "recipientsTotal": counts["total"],
        "recipientsSent": counts["sent"],
        "recipientsFailed": counts["failed"],
        "createdAt": c.created_at.isoformat(),
        "updatedAt": c.updated_at.isoformat(),
    }

    if include_recipients:
        recipients = db.query(CampaignRecipient).filter(CampaignRecipient.campaign_id == c.id).all()
        payload["recipients"] = [
            {
                "id": r.id,
                "email": r.email,
                "phone": getattr(r, "phone", "") or "",
                "name": r.name,
                "company": r.company,
                "customVariables": r.custom_variables,
                "status": r.status,
                "sentAt": r.sent_at.isoformat() if r.sent_at else None,
                "errorMessage": r.error_message,
            }
            for r in recipients
        ]
    return payload


def _require_email_oauth(db: Session, user: User):
    oauth = get_google_oauth_token(db, user.id)
    if not oauth or not oauth.provider_email:
        raise HTTPException(status_code=400, detail="Connect a Google account first.")
    return oauth


def _require_whatsapp(db: Session, user: User):
    wa = get_whatsapp_token(db, user.id)
    if not wa or not wa.provider_email:
        raise HTTPException(status_code=400, detail="Connect WhatsApp first.")
    return wa


@router.get("/quota")
def daily_quota(
    channel: str = Query("email", pattern="^(email|whatsapp)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if channel == "whatsapp":
        wa = _require_whatsapp(db, current_user)
        return get_daily_quota(db, current_user.id, wa.provider_email, "whatsapp")
    oauth = _require_email_oauth(db, current_user)
    return get_daily_quota(db, current_user.id, oauth.provider_email, "email")


@router.get("/templates")
def list_templates(
    channel: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(EmailTemplate).filter(EmailTemplate.user_id == current_user.id)
    if channel:
        q = q.filter(EmailTemplate.channel == channel)
    templates = q.order_by(EmailTemplate.updated_at.desc()).all()
    return {"templates": [_serialize_template(t) for t in templates]}


@router.post("/templates")
def create_template(
    payload: TemplateCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    variables = (
        extract_variables(f"{payload.subject} {payload.body}")
        if payload.templateType == "dynamic"
        else []
    )
    if payload.templateType == "dynamic" and not variables:
        raise HTTPException(
            status_code=400,
            detail="Dynamic templates must include at least one variable like {{name}}.",
        )
    template = EmailTemplate(
        user_id=current_user.id,
        name=payload.name,
        channel=payload.channel,
        template_type=payload.templateType,
        subject=payload.subject,
        body=payload.body,
        links_json=json.dumps(payload.links),
        attachments_json=json.dumps([a.model_dump() for a in payload.attachments]),
        variables_json=json.dumps(variables),
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return {"template": _serialize_template(template)}


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    payload: TemplateCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.get(EmailTemplate, template_id)
    if not template or template.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Template not found")

    variables = (
        extract_variables(f"{payload.subject} {payload.body}")
        if payload.templateType == "dynamic"
        else []
    )
    template.name = payload.name
    template.channel = payload.channel
    template.template_type = payload.templateType
    template.subject = payload.subject
    template.body = payload.body
    template.links_json = json.dumps(payload.links)
    template.attachments_json = json.dumps([a.model_dump() for a in payload.attachments])
    template.variables_json = json.dumps(variables)
    template.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(template)
    return {"template": _serialize_template(template)}


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.get(EmailTemplate, template_id)
    if not template or template.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Template not found")
    db.delete(template)
    db.commit()
    return {"message": "Template deleted"}


@router.get("/list")
def list_campaigns(
    status: str | None = Query(None),
    channel: str | None = Query(None, pattern="^(email|whatsapp)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Campaign).filter(Campaign.user_id == current_user.id)
    if channel:
        q = q.filter(Campaign.channel == channel)
    if status:
        statuses = [s.strip() for s in status.split(",")]
        q = q.filter(Campaign.status.in_(statuses))

    total = q.count()
    campaigns = (
        q.options(joinedload(Campaign.template))
        .order_by(Campaign.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    counts = _recipient_counts(db, [c.id for c in campaigns])
    return {
        "campaigns": [
            _serialize_campaign(
                c,
                db,
                include_recipients=False,
                counts=counts.get(c.id),
                template_name=c.template.name if c.template else None,
            )
            for c in campaigns
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "totalPages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"campaign": _serialize_campaign(campaign, db)}


@router.post("/")
def create_campaign(
    payload: CampaignCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.get(EmailTemplate, payload.templateId)
    if not template or template.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Template not found")

    channel = template.channel
    if channel == "email":
        oauth = _require_email_oauth(db, current_user)
        sender = oauth.provider_email
        quota = get_daily_quota(db, current_user.id, sender, "email")
    elif channel == "whatsapp":
        wa = _require_whatsapp(db, current_user)
        sender = wa.provider_email
        quota = get_daily_quota(db, current_user.id, sender, "whatsapp")
    else:
        raise HTTPException(status_code=400, detail="Unsupported template channel.")

    if len(payload.recipients) > quota["remaining"]:
        raise HTTPException(
            status_code=400,
            detail=f"Daily limit exceeded. {quota['remaining']} sends remaining today.",
        )

    scheduled_at = _to_utc_naive(payload.scheduledAt)
    if scheduled_at and scheduled_at <= _utc_now():
        raise HTTPException(status_code=400, detail="Scheduled time must be in the future.")

    template_type = getattr(template, "template_type", None) or "simple"
    validation_errors = validate_recipients_for_template(
        channel,
        template_type,
        template.subject,
        template.body,
        payload.recipients,
    )
    if validation_errors:
        raise HTTPException(status_code=400, detail="; ".join(validation_errors[:5]))

    status = "scheduled" if scheduled_at else "active"
    campaign = Campaign(
        user_id=current_user.id,
        template_id=template.id,
        name=payload.name,
        channel=channel,
        status=status,
        scheduled_at=scheduled_at,
        from_email=sender if channel == "email" else None,
        from_phone=sender if channel == "whatsapp" else None,
        started_at=None if scheduled_at else _utc_now(),
    )
    db.add(campaign)
    db.flush()

    for r in payload.recipients:
        db.add(
            CampaignRecipient(
                campaign_id=campaign.id,
                email=r.email.lower().strip() if r.email else "",
                phone=normalize_phone(r.phone) if channel == "whatsapp" else (r.phone or ""),
                name=r.name,
                company=r.company,
                custom_variables_json=json.dumps(r.customVariables),
            )
        )
    sync_campaign_recipients_to_contacts(db, campaign)
    db.commit()
    db.refresh(campaign)

    if status == "active":
        background_tasks.add_task(trigger_campaign_async, campaign.id)

    return {"campaign": _serialize_campaign(campaign, db)}


@router.put("/{campaign_id}")
def update_campaign(
    campaign_id: int,
    payload: CampaignUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status in ("completed", "failed"):
        raise HTTPException(status_code=400, detail="Completed campaigns cannot be edited.")

    channel = getattr(campaign, "channel", None) or "email"

    if payload.name:
        campaign.name = payload.name
    if payload.templateId:
        template = db.get(EmailTemplate, payload.templateId)
        if not template or template.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Template not found")
        campaign.template_id = template.id
        channel = template.channel
        campaign.channel = channel
    if payload.scheduledAt is not None:
        scheduled_at = _to_utc_naive(payload.scheduledAt)
        if scheduled_at and scheduled_at <= _utc_now():
            raise HTTPException(status_code=400, detail="Scheduled time must be in the future.")
        campaign.scheduled_at = scheduled_at
    if payload.recipients is not None:
        if len(payload.recipients) > MAX_RECIPIENTS_PER_CAMPAIGN:
            raise HTTPException(status_code=400, detail=f"Max {MAX_RECIPIENTS_PER_CAMPAIGN} recipients.")
        template = db.get(EmailTemplate, campaign.template_id)
        if template:
            template_type = getattr(template, "template_type", None) or "simple"
            validation_errors = validate_recipients_for_template(
                channel,
                template_type,
                template.subject,
                template.body,
                payload.recipients,
            )
            if validation_errors:
                raise HTTPException(status_code=400, detail="; ".join(validation_errors[:5]))
        db.query(CampaignRecipient).filter(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status == "pending",
        ).delete()
        for r in payload.recipients:
            db.add(
                CampaignRecipient(
                    campaign_id=campaign.id,
                    email=r.email.lower().strip() if r.email else "",
                    phone=normalize_phone(r.phone) if channel == "whatsapp" else (r.phone or ""),
                    name=r.name,
                    company=r.company,
                    custom_variables_json=json.dumps(r.customVariables),
                )
            )
        sync_campaign_recipients_to_contacts(db, campaign)

    campaign.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(campaign)
    return {"campaign": _serialize_campaign(campaign, db)}


@router.post("/{campaign_id}/pause")
def pause_campaign(
    campaign_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status != "active":
        raise HTTPException(status_code=400, detail="Only active campaigns can be paused.")
    campaign.status = "paused"
    campaign.updated_at = datetime.utcnow()
    db.commit()
    return {"campaign": _serialize_campaign(campaign, db)}


@router.post("/{campaign_id}/resume")
def resume_campaign(
    campaign_id: int,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status != "paused":
        raise HTTPException(status_code=400, detail="Only paused campaigns can be resumed.")
    campaign.status = "active"
    campaign.updated_at = datetime.utcnow()
    db.commit()
    background_tasks.add_task(trigger_campaign_async, campaign.id)
    return {"campaign": _serialize_campaign(campaign, db)}


@router.post("/{campaign_id}/run")
def run_campaign_now(
    campaign_id: int,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in ("scheduled", "paused"):
        raise HTTPException(status_code=400, detail="Campaign cannot be run now.")
    campaign.status = "active"
    campaign.started_at = datetime.utcnow()
    campaign.updated_at = datetime.utcnow()
    db.commit()
    background_tasks.add_task(trigger_campaign_async, campaign.id)
    return {"campaign": _serialize_campaign(campaign, db)}
