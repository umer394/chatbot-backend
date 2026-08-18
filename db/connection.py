import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from db.models import Base

load_dotenv()


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required in .env (Neon PostgreSQL connection string)")

engine = create_engine(
    _normalize_database_url(DATABASE_URL),
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _migrate_oauth_columns()


def _migrate_oauth_columns() -> None:
    statements = [
        "ALTER TABLE user_oauth_tokens ADD COLUMN IF NOT EXISTS provider_email VARCHAR(255)",
        "ALTER TABLE user_oauth_tokens ADD COLUMN IF NOT EXISTS access_token_encrypted TEXT",
        "ALTER TABLE user_oauth_tokens ADD COLUMN IF NOT EXISTS token_expires_at TIMESTAMP",
        "ALTER TABLE user_oauth_tokens ADD COLUMN IF NOT EXISTS scopes TEXT",
        "ALTER TABLE email_templates ADD COLUMN IF NOT EXISTS template_type VARCHAR(20) DEFAULT 'simple'",
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS channel VARCHAR(20) DEFAULT 'email'",
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS from_phone VARCHAR(50)",
        "ALTER TABLE campaign_recipients ADD COLUMN IF NOT EXISTS phone VARCHAR(50) DEFAULT ''",
        "CREATE INDEX IF NOT EXISTS ix_campaigns_user_channel_status ON campaigns (user_id, channel, status)",
        "CREATE INDEX IF NOT EXISTS ix_campaigns_status_scheduled ON campaigns (status, scheduled_at)",
        "CREATE INDEX IF NOT EXISTS ix_recipients_campaign_status ON campaign_recipients (campaign_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_contacts_user_channel_status ON contacts (user_id, channel, status)",
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def check_db_connection() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
