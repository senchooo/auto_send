from pathlib import Path
import gspread
from gspread.utils import rowcol_to_a1

from models import DataPx, QueueItem



class SheetManager:
    def __init__(self, service_acc_path: str | Path, spreadsheet_id: str, worksheet_name: str, col_map: dict[str, int]) -> None:
        self.client = gspread.service_account(filename=Path(service_acc_path))
        self.sheet = self.client.open_by_key(spreadsheet_id).worksheet(worksheet_name)
        self.col_map = col_map


    def _get_val(self, row: list[str], key: str) -> str:
        if key not in self.col_map:
            return ""

        col_idx = self.col_map[key] - 1
        if 0 <= col_idx < len(row):
            return row[col_idx].strip()
        return ""


    def get_pending_queue(self) -> list[QueueItem]:
        print("read queue from spreadsheet")
        all_rows = self.sheet.get_all_values()
        queue: list[QueueItem] = []

        for row_idx, row in enumerate(all_rows[4:], start=5):
            trigger_val = self._get_val(row, "trigger").upper()
            status_val = self._get_val(row, "status").upper()

            if trigger_val == "TRUE" and not status_val.startswith("DONE"):
                px = DataPx(
                    accession=self._get_val(row, "accession"),
                    name = self._get_val(row, "name"),
                    exam = self._get_val(row, "exam"),
                    rm = self._get_val(row, "rm"),
                    wa_number = self._get_val(row, "wa_number"),
                    date_exam = self._get_val(row, "date_exam")
                )

                if not px.accession:
                    print(f"[WARNING] line {row_idx} checkbox is TRUE, but accession number is empty")
                    self.mark_error(row_idx, "Accession number is empty")
                    continue

                if not px.rm:
                    print(f"[WARNING] line {row_idx} Checkbox is True, but RM is empty")
                    self.mark_error(row_idx, "RM is empty")
                    continue

                if len(px.wa_number) < 8:
                    print(f"[WARNING] line {row_idx} checkbox is TRUE, but WA number is empty")
                    self.mark_error(row_idx, "invalid or empty WA number")
                    continue

                queue.append(QueueItem(row_number=row_idx, px=px))

        print(f'found {len(queue)} patient in queue')
        return queue


    def mark_success(self, row_number: int, wa_url: str, px: DataPx) -> None:
        safe_wa_url = wa_url.replace('"', '""')
        wa_formula = f'=HYPERLINK("{safe_wa_url}"; "Send WA")'

        payload = [
            {
                "range": rowcol_to_a1(row_number, self.col_map["time_exam"]),
                "values": [[px.time_exam]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["time_read"]),
                "values": [[px.time_read]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["status"]),
                "values": [["DONE"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["link_wa"]),
                "values": [[wa_formula]]
            }
        ]

        self.sheet.batch_update(payload, value_input_option="USER_ENTERED")


    def mark_error (self, row_number: int, error_msg: str) -> None:
        clean_err = str(error_msg).strip().splitlines()[0] if error_msg else "Unknown Error"

        payload = [
            {
                "range": rowcol_to_a1(row_number, self.col_map["status"]),
                "values": [[f"ERROR: {clean_err}"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["trigger"]),
                "values": [[False]]
            }
        ]

        self.sheet.batch_update(payload, value_input_option="USER_ENTERED")