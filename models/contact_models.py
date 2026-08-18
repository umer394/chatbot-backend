from pydantic import BaseModel, Field


class ContactCreate(BaseModel):
    channel: str = Field(..., pattern="^(email|whatsapp)$")
    contactValue: str = Field(..., min_length=1, max_length=255)
    businessName: str = Field(default="", max_length=255)


class ContactUpdate(BaseModel):
    businessName: str | None = Field(default=None, max_length=255)
    status: str | None = Field(default=None, pattern="^(pending|sent|failed)$")


class ContactBulkItem(BaseModel):
    channel: str = Field(..., pattern="^(email|whatsapp)$")
    contactValue: str = Field(..., min_length=1, max_length=255)
    businessName: str = Field(default="", max_length=255)


class ContactBulkCreate(BaseModel):
    contacts: list[ContactBulkItem] = Field(..., min_length=1, max_length=500)
