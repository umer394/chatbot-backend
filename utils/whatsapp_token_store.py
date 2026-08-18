from datetime import datetime

from sqlalchemy.orm import Session

from db.models import UserOAuthToken

WHATSAPP_PROVIDER = "whatsapp"


def get_whatsapp_token(db: Session, user_id: int) -> UserOAuthToken | None:
    return (
        db.query(UserOAuthToken)
        .filter(UserOAuthToken.user_id == user_id, UserOAuthToken.provider == WHATSAPP_PROVIDER)
        .first()
    )


def save_whatsapp_token(db: Session, user_id: int, phone: str, status: str = "connected") -> UserOAuthToken:
    record = get_whatsapp_token(db, user_id)
    if not record:
        record = UserOAuthToken(user_id=user_id, provider=WHATSAPP_PROVIDER)
        db.add(record)
    record.provider_email = phone
    record.scopes = status
    record.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(record)
    return record


def delete_whatsapp_token(db: Session, user_id: int) -> None:
    record = get_whatsapp_token(db, user_id)
    if record:
        db.delete(record)
        db.commit()
