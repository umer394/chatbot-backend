from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from db.connection import check_db_connection, get_db, init_db
from db.models import User
from routes.auth_routes import router as auth_router
from routes.campaign_routes import router as campaign_router
from routes.contact_routes import router as contact_router
from routes.google_routes import router as google_router
from routes.whatsapp_routes import router as whatsapp_router
from utils.campaign_scheduler import start_campaign_scheduler, stop_campaign_scheduler
from utils.whatsapp_bridge_manager import start_whatsapp_bridge, stop_whatsapp_bridge
from utils.app_settings import cors_origins
from utils.deps import get_current_user
from utils.gmail_utils import send_gmail_message
from utils.token_store import get_google_oauth_token, get_valid_access_token


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    check_db_connection()
    start_whatsapp_bridge()
    start_campaign_scheduler()
    yield
    stop_campaign_scheduler()
    stop_whatsapp_bridge()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(google_router)
app.include_router(whatsapp_router)
app.include_router(campaign_router)
app.include_router(contact_router)


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, list):
        message = detail[0].get("msg", "Validation error") if detail else "Validation error"
    else:
        message = detail
    return JSONResponse(status_code=exc.status_code, content={"error": message})


class Email(BaseModel):
    to: list[str] | str
    subject: str
    body: str


@app.post("/send-email")
async def send_bulk_emails(
    data: Email,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    oauth = get_google_oauth_token(db, current_user.id)
    if not oauth or not oauth.provider_email:
        raise HTTPException(
            status_code=400,
            detail="Connect a Google account before sending email campaigns.",
        )

    recipients = data.to if isinstance(data.to, list) else [data.to]
    access_token = await get_valid_access_token(db, current_user.id)

    sent = []
    failed = []

    for recipient in recipients:
        try:
            await send_gmail_message(
                access_token=access_token,
                from_email=oauth.provider_email,
                to_email=recipient,
                subject=data.subject,
                body=data.body,
            )
            sent.append(recipient)
        except Exception as e:
            failed.append({"email": recipient, "error": str(e)})

    return {"status": "done", "sent": sent, "failed": failed, "from": oauth.provider_email}


@app.get("/")
def main():
    return {"message": "Hello from chatbot-backend!"}


@app.get("/health")
def health():
    check_db_connection()
    return {"status": "ok", "database": "connected"}


if __name__ == "__main__":
    print(main())
