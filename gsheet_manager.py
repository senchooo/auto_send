from pathlib import Path
import logging
import time
from typing import Callable, TypeVar

import gspread
from gspread.utils import rowcol_to_a1, ValueInputOption
from gspread.exceptions import APIError
from requests.exceptions import RequestException

from models import PatientRecord, QueueItem

logger = logging.getLogger(__name__)
T = TypeVar("T")


class SheetManager:
    """Manages reading queued rows and batch-updating statuses in Google Sheets"""

    REQUIRED_COLUMNS = (
        "name",
        "mrn",
        "exam",
        "exam_time",
        "report_time",
        "accession",
        "whatsapp_number",
        "trigger",
        "status",
        "whatsapp_link"
    )

    # HTTP status codes considered transient and safe to retry with backoff
    RETRYABLE_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
    MAX_ERROR_LENGTH = 200

    def __init__(self, service_account_path: str | Path, spreadsheet_id: str, worksheet_name: str, col_map: dict[str, int], start_row: int = 5, formula_sep: str = ";") -> None:
        # Validate column mapping to prevent late keyError or accidental
        # overwrites across overlapping column indices
        missing_cols = [col for col in self.REQUIRED_COLUMNS if col not in col_map]
        if missing_cols:
            raise ValueError(f"Missing required col_map keys: {', '.join(missing_cols)}")

        invalid_cols = [f"{key}={val}" for key, val in col_map.items() if isinstance(val, bool) or not isinstance(val, int) or val < 1]
        if invalid_cols:
            raise ValueError(f"col_map values must be integer >= 1: {', '.join(invalid_cols)}")

        seen_indices: dict[int, str] = {}
        duplicates: list[str] = []
        for key, val in col_map.items():
            if val in seen_indices:
                duplicates.append(f"{seen_indices[val]} & {key} -> col {val}")
            else:
                seen_indices[val] = key

        if duplicates:
            raise ValueError(f"Duplicate col_map indices: {', '.join(duplicates)}")

        if isinstance(start_row, bool) or not isinstance(start_row, int) or start_row < 1:
            raise ValueError("start_row must be an integer >= 1")

        self.client = gspread.service_account(filename=Path(service_account_path))
        self.sheet = self._execute_with_retry(lambda: self.client.open_by_key(spreadsheet_id).worksheet(worksheet_name))
        self.col_map = col_map
        self.start_row = start_row
        self.formula_sep = formula_sep

    @classmethod
    def _execute_with_retry(cls, func: Callable[[], T], max_attempts: int = 3) -> T:
        """Run Google Sheet API call with exponential backoff on transient failures"""
        for attempt in range(1, max_attempts + 1):
            try:
                return func()
            except (APIError, RequestException) as err:
                status_code = None
                if isinstance(err, APIError):
                    status_code = getattr(err, "code", None) or getattr(getattr(err, "response", None), "status_code", None)

                is_retryable = (isinstance(err, RequestException) or status_code in cls.RETRYABLE_HTTP_CODES)
                if not is_retryable or attempt == max_attempts:
                    raise

                wait_sec = 2 ** (attempt-1)
                logger.warning("Google Sheets transient error (attempt %s/%s, retry in %ss): %s", attempt, max_attempts, wait_sec, err)
                time.sleep(wait_sec)
        raise RuntimeError("Unreachable retry state")

    def _batch_update(self, payload: list[dict]) -> None:
        self._execute_with_retry(lambda: self.sheet.batch_update(payload, value_input_option=ValueInputOption.user_entered))

    def _get_val(self, row: list[str], key: str) -> str:
        """Safely retrieve and strip a cell value using 1-based column map"""
        if key not in self.col_map:
            return ""

        col_idx = self.col_map[key] - 1
        if 0 <= col_idx < len(row):
            return row[col_idx].strip()
        return ""

    def _build_error_payload(self, row_number: int, error_msg: str) -> list[dict]:
        """Build batch payload that logs the error and unchecks the trigger box"""
        lines = str(error_msg or "").strip().splitlines()
        clean_err = (lines[0] if lines else "Unknown Error")[: self.MAX_ERROR_LENGTH]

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
        """Fetch row marked for processing (trigger=TRUE and status != DONE)
        invalid rows are collected and written back in a single batch_update call"""
        logger.info("Reading queue from spreadsheet")
        all_rows = self._execute_with_retry(self.sheet.get_all_values)
        queue: list[QueueItem] = []
        error_payload: list[dict] = []

        for row_idx, row in enumerate(all_rows[self.start_row - 1:], start=self.start_row):
            trigger_val = self._get_val(row, "trigger").upper()
            status_val = self._get_val(row, "status").upper()

            if trigger_val == "TRUE" and not status_val.startswith("DONE"):
                patient = PatientRecord(
                    accession=self._get_val(row, "accession"),
                    name=self._get_val(row, "name"),
                    exam=self._get_val(row, "exam"),
                    mrn=self._get_val(row, "mrn"),
                    whatsapp_number=self._get_val(row, "whatsapp_number"),
                    exam_date=self._get_val(row, "exam_date")
                )

                error_reason = patient.validate_for_queue()
                if error_reason:
                    logger.warning("Row %s skipped: %s", row_idx, error_reason)
                    error_payload.extend(self._build_error_payload(row_idx, error_reason))
                    continue

                queue.append(QueueItem(row_number=row_idx, patient=patient))

        if error_payload:
            self._batch_update(error_payload)
        
        logger.info("Found %s patient in queue", len(queue))
        return queue

    def mark_success(self, row_number: int, whatsapp_url: str, patient: PatientRecord) -> None:
        """Write extracted timestamps, DONE status, and clickable Whatsapp hyperlink"""
        # Escape double quotes inside URL to keep HYPERLINK formula valid
        safe_url = whatsapp_url.replace('"', '""')
        # Use configurable formula separator (';' for ID/EU locales, ',' for US)
        whatsapp_formula = f'=HYPERLINK("{safe_url}"{self.formula_sep} "Send WhatsApp")'

        payload = [
            {
                "range": rowcol_to_a1(row_number, self.col_map["exam_time"]),
                "values": [[patient.exam_time or "-"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["report_time"]),
                "values": [[patient.report_time or "-"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["status"]),
                "values": [["DONE"]]
            },
            {
                "range": rowcol_to_a1(row_number, self.col_map["whatsapp_link"]),
                "values": [[whatsapp_formula]]
            }
        ]

        self._batch_update(payload)

    def mark_error(self, row_number: int, error_msg: str) -> None:
        """Record row-level error and reset its checkbox"""
        self._batch_update(self._build_error_payload(row_number, error_msg))