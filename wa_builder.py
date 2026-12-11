from datetime import datetime, timezone, timedelta
from urllib.parse import quote

from models import PatientRecord


class WhatsAppLinkBuilder:
    """Builds URL-encoded WhatsApp click-to-chat links for radiology patients"""

    BASE_URL = "https://wa.me"
    DEFAULT_GREETINGS: dict[str, str] = {
        "morning": "Good Morning",
        "midday": "Good Afternoon",
        "afternoon": "Good Afternoon",
        "evening": "Good Evening"
    }

    def __init__(self, message_template: str, utc_offset_hours: int = 7, greetings: dict[str, str] | None = None) -> None:
        if not message_template or not message_template.strip():
            raise ValueError("Message template cannot be empty")
        
        self.message_template = message_template.strip()
        self.tz = timezone(timedelta(hours=utc_offset_hours))
        self.greetings = {**self.DEFAULT_GREETINGS, **(greetings or {})}

        # Fail-fast template check
        # than after PACS extraction has already completed
        try:
            self.message_template.format(
                greeting="",
                name="",
                exam_date="",
                exam="",
                pacs_link=""
            )
        except (KeyError, ValueError) as err:
            raise ValueError(f"Invalid placeholder in message_template: {err}") from err

    def _get_time_greeting(self) -> str:
        """Select a time-appropriate greeting based on the configured timezone"""
        current_hour = datetime.now(self.tz).hour

        if 4 <= current_hour < 11:
            return self.greetings["morning"]
        elif 11 <= current_hour < 15:
            return self.greetings["midday"]
        elif 15 <= current_hour < 18:
            return self.greetings["afternoon"]
        else:
            return self.greetings["evening"]

    def compose(self, patient: PatientRecord, pacs_link: str) -> str:
        """Render final WhatsApp message body"""
        clean_link = (pacs_link or "").strip()
        if not clean_link or not clean_link.startswith(("http://", "https://")):
            raise ValueError(f"Invalid or empty PACS link for {patient.accession}")

        greeting = self._get_time_greeting()
        return self.message_template.format(
            greeting=greeting,
            name=patient.name,
            exam_date=patient.exam_date or "-",
            exam=patient.exam,
            pacs_link=clean_link
        )

    def build_link(self, patient: PatientRecord, pacs_link: str) -> str:
        """Create fully URL-encoded 'wa.me' link ready for google sheet"""
        if not patient.is_valid_whatsapp:
            raise ValueError(f"Invalid WhatsApp Number for {patient.accession}")

        message = self.compose(patient, pacs_link)
        # Encode all reserved character
        encoded_message = quote(message, safe="")

        return f"{self.BASE_URL}/{patient.whatsapp_number}?text={encoded_message}"
