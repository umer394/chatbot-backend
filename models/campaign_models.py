import base64
import json
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from utils.campaign_service import MAX_RECIPIENTS_PER_CAMPAIGN


class AttachmentPayload(BaseModel):
    name: str
    mimeType: str = "application/octet-stream"
    contentBase64: str

    @field_validator("contentBase64")
    @classmethod
    def validate_attachment_size(cls, v: str) -> str:
        try:
            size = len(base64.b64decode(v, validate=True))
        except Exception as exc:
            raise ValueError("Invalid attachment encoding") from exc
        max_bytes = 10 * 1024 * 1024
        if size > max_bytes:
            raise ValueError(f"Attachment exceeds {max_bytes // (1024 * 1024)} MB limit")
        return v


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    channel: str = Field(default="email", pattern="^(email|whatsapp)$")
    templateType: str = Field(default="simple", pattern="^(simple|dynamic)$")
    subject: str = ""
    body: str = Field(min_length=1)
    links: list[str] = []
    attachments: list[AttachmentPayload] = []
    variables: list[str] = []


class RecipientCreate(BaseModel):
    email: str = ""
    phone: str = ""
    name: str = ""
    company: str = ""
    customVariables: dict[str, str] = {}


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    templateId: int
    scheduledAt: datetime | None = None
    recipients: list[RecipientCreate] = Field(min_length=1)

    @field_validator("recipients")
    @classmethod
    def validate_recipient_count(cls, v: list[RecipientCreate]) -> list[RecipientCreate]:
        if len(v) > MAX_RECIPIENTS_PER_CAMPAIGN:
            raise ValueError(f"Maximum {MAX_RECIPIENTS_PER_CAMPAIGN} recipients per campaign")
        return v


class CampaignUpdate(BaseModel):
    name: str | None = None
    templateId: int | None = None
    scheduledAt: datetime | None = None
    recipients: list[RecipientCreate] | None = None
    status: str | None = None
