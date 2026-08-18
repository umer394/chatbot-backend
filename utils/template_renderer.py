import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from models.campaign_models import RecipientCreate


def extract_variables(text: str) -> list[str]:
    matches = re.findall(r"\{\{(\w+)\}\}", text)
    return list(dict.fromkeys(matches))


def get_required_variables(template_type: str, subject: str, body: str) -> list[str]:
    if template_type != "dynamic":
        return []
    return [v for v in extract_variables(f"{subject} {body}") if v != "email"]


def render_template(text: str, context: dict[str, str]) -> str:
    result = text
    for key, value in context.items():
        result = result.replace(f"{{{{{key}}}}}", str(value))
    return result


def build_recipient_context(
    email: str,
    name: str,
    company: str,
    custom_variables: dict,
    phone: str = "",
) -> dict[str, str]:
    context = {
        "email": email or "",
        "phone": phone or "",
        "name": name or "",
        "company": company or "",
    }
    for key, value in custom_variables.items():
        context[key] = str(value)
    return context


PHONE_RE = re.compile(r"^\+?[1-9]\d{6,14}$")


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if not digits:
        return ""
    return f"+{digits}"


def validate_recipients_for_template(
    channel: str,
    template_type: str,
    subject: str,
    body: str,
    recipients: list["RecipientCreate"],
) -> list[str]:
    """Return human-readable validation errors for dynamic template recipients."""
    if template_type != "dynamic":
        errors: list[str] = []
        for index, recipient in enumerate(recipients, start=1):
            if channel == "whatsapp":
                phone = normalize_phone(recipient.phone)
                if not phone or not PHONE_RE.match(phone):
                    errors.append(f"Row {index}: invalid phone number")
            else:
                if not recipient.email.strip():
                    errors.append(f"Row {index}: email is required")
        return errors

    required = get_required_variables(template_type, subject, body)
    errors: list[str] = []

    for index, recipient in enumerate(recipients, start=1):
        if channel == "whatsapp":
            phone = normalize_phone(recipient.phone)
            if not phone or not PHONE_RE.match(phone):
                errors.append(f"Row {index}: invalid phone number")
        elif not recipient.email.strip():
            errors.append(f"Row {index}: email is required")

        context = build_recipient_context(
            recipient.email,
            recipient.name,
            recipient.company,
            recipient.customVariables,
            recipient.phone,
        )

        for variable in required:
            if variable in ("email", "phone"):
                continue
            if not str(context.get(variable, "")).strip():
                errors.append(f"Row {index}: missing value for {{{{{variable}}}}}")

        rendered_subject = render_template(subject, context)
        rendered_body = render_template(body, context)
        if re.search(r"\{\{\w+\}\}", rendered_subject) or re.search(r"\{\{\w+\}\}", rendered_body):
            errors.append(f"Row {index}: some variables are still unmapped in the preview")

    return errors
