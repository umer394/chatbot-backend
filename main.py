

from pydantic import BaseModel
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from email_utils import send_email
from routes.auth_routes import router as auth_router

from dotenv import load_dotenv
import os
load_dotenv()
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Common frontend ports
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
# Include routers
app.include_router(auth_router)

class Email(BaseModel):
    to: list[str] | str
    subject: str
    body: str

@app.post("/send-email")
def send_bulk_emails(data: Email):
    sent = []
    failed = []

    for recipient in data.to:
        try:
            send_email(recipient, data.subject, data.body)
            sent.append(recipient)
        except Exception as e:
            failed.append({"email": recipient, "error": str(e)})
    print(sent, failed)
    return {"status": "done", "sent": sent, "failed": failed}



@app.get("/")
def main():
    print("Hello from chatbot-backend!")
    return {"message": "Hello from chatbot-backend!"}


if __name__ == "__main__":
    main()
