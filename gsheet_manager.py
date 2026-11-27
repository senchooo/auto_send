from pathlib import Path
import logging

import gspread
from gspread.utils import rowcol_to_a1, ValueInputOption

from models import DataPx, QueueItem

logger = logging.getLogger(__name__)


class SheetManager:
    REQUIRED_COLUMNS = (
        "name",
        "rm",
        "exam",
        "time_exam",
        "time_read",
        "accession",
        "wa_number",
        "trigger",
        "status",
        "link_wa"
    )

    def __init__(self, service_acc_path: str | Path, spreadsheet_id: str, worksheet_name: str, col_map: dict[str, int], start_row: int = 5) -> None:
        missing_cols = [col for col in self.REQUIRED_COLUMNS if col not in col_map]
        if missing_cols:
            raise ValueError(f"Missing required col_map keys: {', '.join(missing_cols)}")

        invalid_cols = [f"{key}={val}" for key, val in col_map.items() if isinstance(val, bool) or not isinstance(val, int) or val < 1]
        if invalid_cols:
            raise ValueError(f"col_map values must be integer >= 1: {', '.join(invalid_cols)}")

        if isinstance(start_row, bool) or not isinstance(start_row, int) or start_row < 1:
            raise ValueError("start_row must be an integer >= 1")

        self.client = gspread.service_account(filename=Path(service_acc_path))
        self.sheet = self.client.open_by_key(spreadsheet_id).worksheet(worksheet_name)
        self.col_map = col_map
        self.start_row = start_row

    def _get_val(self, row: list[str], key: str) -> str:
        if key not in self.col_map:
            return ""

        col_idx = self.col_map[key] - 1
        if 0 <= col_idx < len(row):
            return row[col_idx].strip()
        return ""

    def _build_error_payload(self, row_number: int, error_msg: str) -> list[dict]:
        lines = str(error_msg or "").strip().splitlines()
        clean_err = lines[0] if lines else "Unknown Error"

        return [
            {
                "range": rowcol_to_a1(row_number, self.col_map["status"]),
                "values": [[f"ERROR: {clean_err}"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["trigger"]),
                "values": [[False]]
            }
        ]

    def get_pending_queue(self) -> list[QueueItem]:
        logger.info("Reading queue from spreadsheet")
        all_rows = self.sheet.get_all_values()
        queue: list[QueueItem] = []
        error_payload: list[dict] = []

        for row_idx, row in enumerate(all_rows[self.start_row - 1:], start=self.start_row):
            trigger_val = self._get_val(row, "trigger").upper()
            status_val = self._get_val(row, "status").upper()

            if trigger_val == "TRUE" and not status_val.startswith("DONE"):
                px = DataPx(
                    accession=self._get_val(row, "accession"),
                    name=self._get_val(row, "name"),
                    exam=self._get_val(row, "exam"),
                    rm=self._get_val(row, "rm"),
                    wa_number=self._get_val(row, "wa_number"),
                    date_exam=self._get_val(row, "date_exam")
                )

                error_reason = px.validate_for_queue()
                if error_reason:
                    logger.warning("Row %s skipped: %s", row_idx, error_reason)
                    error_payload.extend(self._build_error_payload(row_idx, error_reason))
                    continue

                queue.append(QueueItem(row_number=row_idx, px=px))

        if error_payload:
            self.sheet.batch_update(error_payload, value_input_option=ValueInputOption.user_entered)
        
        logger.info("Found %s patient in queue", len(queue))
        return queue

    def mark_success(self, row_number: int, wa_url: str, px: DataPx) -> None:
        safe_wa_url = wa_url.replace('"', '""')
        wa_formula = f'=HYPERLINK("{safe_wa_url}"; "Send WA")'

        payload = [
            {
                "range": rowcol_to_a1(row_number, self.col_map["time_exam"]),
                "values": [[px.time_exam or "-"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["time_read"]),
                "values": [[px.time_read or "-"]]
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

        self.sheet.batch_update(payload, value_input_option=ValueInputOption.user_entered)

    def mark_error(self, row_number: int, error_msg: str) -> None:
        payload = self._build_error_payload(row_number, error_msg)
        self.sheet.batch_update(payload, value_input_option=ValueInputOption.user_entered)