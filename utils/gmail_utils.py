import base64
from email import encoders
from email.mime.application import MIMEApplication
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import httpx

GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def _build_raw_message(
    from_email: str,
    to_email: str,
    subject: str,
    body: str,
    links: list[str] | None = None,
    attachments: list[dict] | None = None,
) -> str:
    links = links or []
    attachments = attachments or []

    full_body = body
    if links:
        full_body += "\n\n---\nLinks:\n" + "\n".join(links)

    if attachments:
        message = MIMEMultipart()
        message.attach(MIMEText(full_body, "plain", "utf-8"))
        for att in attachments:
            data = base64.b64decode(att["contentBase64"])
            mime = att.get("mimeType") or "application/octet-stream"
            name = att.get("name", "attachment")

            if mime == "application/pdf" or name.lower().endswith(".pdf"):
                part = MIMEApplication(data, _subtype="pdf")
            elif "/" in mime:
                maintype, subtype = mime.split("/", 1)
                part = MIMEBase(maintype, subtype)
                part.set_payload(data)
                encoders.encode_base64(part)
            else:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(data)
                encoders.encode_base64(part)

            part.add_header("Content-Disposition", f'attachment; filename="{name}"')
            message.attach(part)
    else:
        message = MIMEText(full_body, "plain", "utf-8")

    message["To"] = to_email
    message["From"] = from_email
    message["Subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    return raw.rstrip("=")


async def send_gmail_message(
    access_token: str,
    from_email: str,
    to_email: str,
    subject: str,
    body: str,
    links: list[str] | None = None,
    attachments: list[dict] | None = None,
) -> dict:
    payload = {
        "raw": _build_raw_message(from_email, to_email, subject, body, links, attachments)
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            GMAIL_SEND_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        if response.status_code >= 400:
            detail = response.text
            raise RuntimeError(f"Gmail API error ({response.status_code}): {detail}")
        return response.json()
