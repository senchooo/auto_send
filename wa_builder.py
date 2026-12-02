from datetime import datetime, timezone, timedelta
from urllib.parse import quote

from models import DataPx


class WaBuilder:
    BASE_URL = "https://wa.me"
    WIB_TZ = timezone(timedelta(hours=7))

    def __init__(self, message_template: str) -> None:
        if not message_template or not message_template.strip():
            raise ValueError("Message template cannot be empty")
        
        self.message_template = message_template.strip()

        try:
            self.message_template.format(
                greeting="",
                name="",
                date_exam="",
                exam="",
                link_pacs=""
            )
        except (KeyError, ValueError) as err:
            raise ValueError(f"Invalid placeholder in message_template: {err}") from err

    @classmethod
    def _get_wib_greeting(cls) -> str:
        current_hour = datetime.now(cls.WIB_TZ).hour

        if 4 <= current_hour < 11:
            return "Selamat Pagi"
        elif 11 <= current_hour < 15:
            return "Selamat Siang"
        elif 15 <= current_hour < 18:
            return "Selamat Sore"
        else:
            return "Selamat Malam"

    def compose(self, px: DataPx, link_pacs: str) -> str:
        clean_link = (link_pacs or "").strip()
        if not clean_link or not clean_link.startswith(("http://", "https://")):
            raise ValueError(f"Invalid or empty PACS link for {px.accession}")

        greeting = self._get_wib_greeting()

        return self.message_template.format(
            greeting=greeting,
            name=px.name,
            date_exam=px.date_exam or "-",
            exam=px.exam,
            link_pacs=clean_link
        )

    def create_wa_link(self, px: DataPx, link_pacs: str) -> str:
        if not px.is_valid_wa:
            raise ValueError(f"Invalid WA Number for {px.accession}")

        message = self.compose(px, link_pacs)
        encoded_message = quote(message, safe="")

        return f"{self.BASE_URL}/{px.wa_number}?text={encoded_message}"
