import re
from dataclasses import dataclass



@dataclass
class DataPx:
    accession: str
    name: str
    exam: str
    rm: str = ""
    wa_number: str =""
    date_exam: str = ""
    time_exam: str = ""
    time_read: str = ""


    def __post_init__(self) -> None:
        self.name = self.name.strip().upper()
        self.accession = str(self.accession).strip()
        self.exam = str(self.exam).strip()
        self.rm = str(self.rm).strip()

        raw_wa = re.sub(r'\D', '', str(self.wa_number))
        if raw_wa.startswith('0'):
            self.wa_number = '62'+raw_wa[1:]
        elif raw_wa.startswith('8'):
            self.wa_number = '62'+raw_wa
        else:
            self.wa_number = raw_wa



@dataclass
class QueueItem:
    row_number: int
    px: DataPx