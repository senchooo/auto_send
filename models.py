import re
from dataclasses import dataclass


@dataclass
class PatientRecord:
    """Normalize patient identifiers (MRN) and phone number (E.164) upon instantiation"""

    accession: str
    name: str
    exam: str
    mrn: str = ""
    whatsapp_number: str = ""
    exam_date: str = ""
    exam_time: str = ""
    report_time: str = ""

    # Default country dialing code applied to local number (62 = Indonesia)
    DEFAULT_COUNTRY_CODE = "62"

    @staticmethod
    def _clean_str(value: object, collapse_space: bool = False) -> str:
        text = "" if value is None else str(value).strip()
        return " ".join(text.split()) if collapse_space else text

    @staticmethod
    def normalize_mrn(value: object) -> str:
        """
        Normalize a Medical Record Number for safe cross-system comparison. 
        Strips separators (hyphens, dots, spaces) and trims leading zeros on purely numeric MRNs 
        """
        clean = re.sub(r"[^A-Za-z0-9]", "", "" if value is None else str(value)).upper()
        if clean.isdigit():
            return clean.lstrip("0") or "0"
        return clean

    @classmethod
    def _normalize_whatsapp(cls, value: object) -> str:
        """Convert raw phone input into E.164 digits without a leading '+' sign.
        International numbers use the ITU '00' exit prefix (e.g., 0061..., 0081...)
        """
        raw_digits = re.sub(r"\D", "", "" if value is None else str(value))
        if not raw_digits:
            return ""

        cc = cls.DEFAULT_COUNTRY_CODE

        # International '00' prefix (check local '0062' first to also fix '006208...')
        if raw_digits.startswith(f"00{cc}"):
            remainder = raw_digits[len(cc) + 2 :].lstrip("0")
            return f"{cc}{remainder}" if remainder else ""
        if raw_digits.startswith("00"):
            return raw_digits[2:].lstrip("0")

        # local number normalization        
        if raw_digits.startswith(f"{cc}0"):
            remainder = raw_digits[len(cc) + 1 :].lstrip("0")
            return f"{cc}{remainder}" if remainder else ""
        if raw_digits.startswith("0"):
            remainder = raw_digits.lstrip("0")
            return f"{cc}{remainder}" if remainder else ""
        if raw_digits.startswith("8"):
            return f"{cc}{raw_digits}"
        
        return raw_digits

    def __post_init__(self) -> None:
        self.name = self._clean_str(self.name, collapse_space=True).upper()
        self.accession = self._clean_str(self.accession)
        self.exam = self._clean_str(self.exam, collapse_space=True)
        self.mrn = self._clean_str(self.mrn)
        self.whatsapp_number = self._normalize_whatsapp(self.whatsapp_number)
        self.exam_date = self._clean_str(self.exam_date)
        self.exam_time = self._clean_str(self.exam_time)
        self.report_time = self._clean_str(self.report_time)

    @property
    def normalized_mrn(self) -> str:
        """Return the separator-free, canonical MRN used for PACS cross-checks"""
        return self.normalize_mrn(self.mrn)

    @property
    def is_valid_whatsapp(self) -> bool:
        """Validate phone number length and format against E.164 bounds (8-15 digits)"""
        return (self.whatsapp_number.isdigit() and not self.whatsapp_number.startswith("0") and 8 <= len(self.whatsapp_number) <= 15)

    def validate_for_queue(self) -> str | None:
        """Fail-fast validation before launching browser automation"""
        if not self.accession:
            return "Accession number is empty"
        if not self.normalized_mrn:
            return "MRN is empty"
        if not self.name or not self.exam:
            return "Patient name or exam is empty"
        if not self.is_valid_whatsapp:
            return "Invalid or empty WhatsApp number"
        return None
 

@dataclass
class QueueItem:
    """Pairs a validated PatientRecord with its 1-based Google Sheet row index"""

    row_number: int
    patient: PatientRecord

    def __post_init__(self) -> None:
        # Guard against booleans
        if (isinstance(self.row_number, bool) or not isinstance(self.row_number, int) or self.row_number < 1):
            raise ValueError(f"row_number must be an integer >= 1, got {self.row_number}")