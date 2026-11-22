from datetime import datetime, timezone, timedelta
from urllib.parse import quote

from models import DataPx



class WaBuilder:
    BASE_URL = "https://wa.me"
    WIB_TZ = timezone(timedelta(hours=7))

    def __init__(self, message_template: str) -> None:
        self.message_template = message_template.strip()


    @staticmethod
    def _get_wib_greeting() -> str:
        current_hour = datetime.now(WaBuilder.WIB_TZ).hour

        if 4 <= current_hour < 11:
            return "Selamat Pagi"
        elif 11 <= current_hour < 15:
            return "Selamat Siang"
        elif 15 <= current_hour < 18:
            return "Selamat Sore"
        else:
            return "Selamat Malam"


    def compose(self, px: DataPx, link_pacs: str) -> str:
        greeting = self._get_wib_greeting()
        tanggal = px.date_exam

        return self.message_template.format(
            greeting = greeting,
            name = px.name,
            date_exam = tanggal,
            exam = px.exam,
            link_pacs = link_pacs
        )


    def create_wa_link(self, px: DataPx, link_pacs: str) -> str:
        if not px.wa_number or len(px.wa_number) < 8:
            raise ValueError(f"Invalid WA Number for {px.name}: {px.wa_number}")

        message = self.compose(px, link_pacs)
        encode = quote(message, safe='')

        return f"{self.BASE_URL}/{px.wa_number}?text={encode}"
