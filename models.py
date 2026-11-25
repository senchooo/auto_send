import re
from dataclasses import dataclass


@dataclass
class DataPx:
    accession: str
    name: str
    exam: str
    rm: str = ""
    wa_number: str = ""
    date_exam: str = ""
    time_exam: str = ""
    time_read: str = ""

    @staticmethod
    def _clean_str(value: object, collapse_space: bool = False) -> str:
        text = "" if value is None else str(value).strip()
        return " ".join(text.split()) if collapse_space else text

    @staticmethod
    def normalize_rm(value: object) -> str:
        clean = re.sub(r"[^A-Za-z0-9]", "", "" if value is None else str(value)).upper()
        if clean.isdigit():
            return clean.lstrip("0") or "0"
        return clean

    @staticmethod
    def _normalize_wa(value: object) -> str:
        raw_wa = re.sub(r"\D", "", "" if value is None else str(value))
        if not raw_wa:
            return ""

        if raw_wa.startswith("0062"):
            remainder = raw_wa[4:].lstrip("0")
            return f"62{remainder}" if remainder else ""
        if raw_wa.startswith("620"):
            remainder = raw_wa[3:].lstrip("0")
            return f"62{remainder}" if remainder else ""
        if raw_wa.startswith("0"):
            remainder = raw_wa.lstrip("0")
            return f"62{remainder}" if remainder else ""
        if raw_wa.startswith("8"):
            return f"62{raw_wa}"
        return raw_wa

    def __post_init__(self) -> None:
        self.name = self._clean_str(self.name, collapse_space=True).upper()
        self.accession = self._clean_str(self.accession)
        self.exam = self._clean_str(self.exam, collapse_space=True)
        self.rm = self._clean_str(self.rm)
        self.wa_number = self._normalize_wa(self.wa_number)
        self.date_exam = self._clean_str(self.date_exam)
        self.time_exam = self._clean_str(self.time_exam)
        self.time_read = self._clean_str(self.time_read)

    @property
    def normalized_rm(self) -> str:
        return self.normalize_rm(self.rm)

    @property
    def is_valid_wa(self) -> bool:
        return (self.wa_number.isdigit() and not self.wa_number.startswith("0") and 8 <= len(self.wa_number) <= 15)

    def validate_for_queue(self) -> str | None:
        if not self.accession:
            return "Accession number is empty"
        if not self.normalized_rm:
            return "RM is empty"
        if not self.name or not self.exam:
            return "Patient name or exam is empty"
        if not self.is_valid_wa:
            return "Invalid or empty WA number"
        return None
 

@dataclass
class QueueItem:
    row_number: int
    px: DataPx

    def __post_init__(self) -> None:
        if isinstance(self.row_number, bool) or not isinstance(self.row_number, int) or self.row_number < 1:
            raise ValueError(f"row_number must be an integer >= 1, got {self.row_number}")