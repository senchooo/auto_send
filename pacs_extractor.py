import re
from pathlib import Path
import logging

from playwright.sync_api import (
    Page, 
    BrowserContext, 
    Error as pwerror,
    TimeoutError as pwtimeout,
    expect as pwexpect
    )

from models import PatientRecord

logger = logging.getLogger(__name__)


class PacsExtractor:
    """Automates stateful batch extraction radiology PDF reports and share URL"""

    # Exam matching these keywords require downloading BOTH main PDF report and all supplementary panel attachments
    SPECIAL_EXAM_KEYWORDS = ("cardiac",)

    def __init__(self, context: BrowserContext, username: str, password: str, download_dir: str | Path, login_url: str) -> None:
        if not login_url or not username or not password:
            raise ValueError("PACS login_url, username, and password are required")

        self.context = context
        self.username = username
        self.password = password
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.login_url = login_url
        self.page: Page = self.context.new_page()

    @property
    def is_page_closed(self) -> bool:
        """Return True if main PACS browser tab has been closed"""
        return self.page.is_closed()
    
    @staticmethod
    def _clean_filename(text: str) -> str:
        """Sanitize text for windows filenames"""
        cleaned = re.sub(r'[\\/*?:"<>|]', "-", str(text or ""))
        return " ".join(cleaned.split()).rstrip(". ")

    @staticmethod
    def _first_error_line(err: pwerror) -> str:
        lines = (err.message or str(err)).splitlines()
        return lines[0] if lines else "Unknown Playwright error"

    @staticmethod
    def _safe_close(page: Page) -> None:
        """Close Playwright page while ignoring race-condition target-closed errors"""
        try:
            if not page.is_closed():
                page.close()
        except pwerror:
            pass

    def login(self) -> None:
        """Authenticate once into PACS web portal and verify Studies dashboard"""
        logger.info('Accessing PACS...')

        # Verify network reachability and server HTTP health
        try:
            response = self.page.goto(self.login_url, timeout=20000)
            if response and response.status >= 400:
                raise RuntimeError(f"Server error: HTTP Status {response.status}")
        except pwtimeout as err: 
            raise RuntimeError('PACS Server timeout') from err
        except pwerror as err:
            raise RuntimeError(f"Failed to connect to internet/server: {self._first_error_line(err)}") from err

        # Dismiss optional cookie consent banner
        try:
            accept_link = self.page.get_by_role("link", name=re.compile("Accept", re.IGNORECASE))
            accept_btn = self.page.get_by_role("button", name=re.compile("Accept", re.IGNORECASE))
            accept_link.or_(accept_btn).first.click(timeout=5000)
        except pwtimeout:
            pass

        # Submit login credentials
        try:
            logger.info('Submitting PACS credentials')
            self.page.get_by_role("textbox", name="Enter your username").fill(self.username, timeout=10000)
            self.page.get_by_role("textbox", name="Enter your password").fill(self.password, timeout=10000)
            self.page.get_by_role("button", name=re.compile("Sign In", re.IGNORECASE)).click()
        except pwerror as err:
            raise RuntimeError(f"Login form not found: {self._first_error_line(err)}") from err

        # Confirm Studies search dashboard visible
        try:
            accession_input = self.page.get_by_role("textbox", name="Accession No.")
            pwexpect(accession_input).to_be_visible(timeout=15000)
            logger.info("PACS login successful")
        except AssertionError as err:
            raise RuntimeError("Login failed, check username, password or PACS server status") from err

    def _search_accession(self, patient: PatientRecord) -> None:
        """Locate unique study row and enforce two-factor patient verification"""
        logger.info("Searching accession %s", patient.accession)

        search_box = self.page.get_by_role("textbox", name="Accession No.")
        search_box.clear()
        search_box.fill(patient.accession)
        self.page.get_by_role("button", name=re.compile("Search", re.IGNORECASE)).click()

        self.page.wait_for_load_state("load")
        try:
            self.page.wait_for_load_state("networkidle", timeout=5000)
        except pwtimeout:
            pass

        # Ensure at least one row contains the searched accession
        matching_cells = self.page.locator('td[data-title="Accession No."]', has_text=patient.accession)
        try:
            pwexpect(matching_cells.first).to_be_visible(timeout=8000)
        except AssertionError as err:
            raise ValueError(f"Accession {patient.accession} not found") from err

        # Require strictly 1 result row to avoid selecting wrong study
        table_rows = self.page.locator("tbody tr")
        try:
            pwexpect(table_rows).to_have_count(1, timeout=5000)
        except AssertionError as err:
            row_count = table_rows.count()
            raise ValueError(f"Found {row_count} results, expected exactly 1 for accession {patient.accession}. Cannot continue") from err

        row = table_rows.first

        # Confirm exact accession match
        actual_accession = row.locator('td[data-title="Accession No."]').inner_text().strip()
        if actual_accession != patient.accession:
            raise ValueError(f"Accession {patient.accession} not found. (closest match: {actual_accession})")

        # Two-factor identity cross-check (Accession + MRN)
        pacs_mrn = row.locator('td[data-title="Patient ID"]').inner_text().strip()
        if not pacs_mrn or PatientRecord.normalize_mrn(pacs_mrn) != patient.normalized_mrn:
            raise ValueError(f"MRN mismatch (Spreadsheets: {patient.mrn or 'empty'} vs PACS: {pacs_mrn or 'empty'})")
        
        logger.info('Accession & MRN verified, extracting study data')

        patient.exam_date = row.locator('td[data-title="Study Date"]').inner_text().strip()
        patient.exam_time = row.locator('td[data-title="Study Time"]').inner_text().strip()

        self.page.wait_for_load_state("load")
        # Select verified study row to reveal action buttons
        row.get_by_role("cell").first.click()

    def _download_reports(self, patient: PatientRecord) -> list[Path]:
        """Open report popup, capture report timestamp, and save PDF file"""
        logger.info("Downloading PDF report")

        show_report_btn = self.page.get_by_role("link", name=re.compile("Show Report", re.IGNORECASE))
        try:
            with self.page.expect_popup(timeout=8000) as report_popup_info:
                show_report_btn.click(timeout=4000)
        except pwtimeout as err:
            raise ValueError("Report not available yet") from err
        report_page = report_popup_info.value

        # Track secondary tabs spawned by PACS during PDF clicks to prevent tab leaks
        extra_popup: list[Page] = []
        report_page.on("popup", lambda popup: extra_popup.append(popup))

        downloaded_path: list[Path] = []

        try:
            report_page.wait_for_load_state("load")

            pdf_link_btn = report_page.get_by_role("link", name=re.compile("Download PDF", re.IGNORECASE))
            attachment_btn = report_page.locator("div.panel-body").get_by_role("button", name=re.compile("Download", re.IGNORECASE))

            # Wait until either standard PDF link or panel attachment buttons appear
            pwexpect(pdf_link_btn.or_(attachment_btn).first).to_be_visible(timeout=15000)

            try:
                report_page.wait_for_load_state("networkidle", timeout=3000)
            except pwtimeout:
                pass

            # Extract radiologist report timestamp (HH:MM) from cell adjacent to "Report Inserted" label
            inserted_cell = report_page.locator("td", has_text=re.compile("Report Inserted", re.IGNORECASE)).locator("xpath=following-sibling::td[1]")

            if inserted_cell.count() > 0:
                raw_inserted = inserted_cell.first.inner_text().strip()
                match_time = re.search(r"\d{1,2}:\d{2}", raw_inserted)
                patient.report_time = match_time.group(0) if match_time else "-"
            else:
                patient.report_time = "-"

            # Determine download strategy
            # - Special exams: main PDF + all panel attachments
            # - Standard exams: download only main PDF
            # - Attachment exams: download only all panel attachments
            exam_lower = patient.exam.lower()
            is_special_exam = any(k in exam_lower for k in self.SPECIAL_EXAM_KEYWORDS)
            has_link_pdf = pdf_link_btn.first.is_visible()

            if is_special_exam:
                logger.info("Download mode: special exam")
                download_btn = ([pdf_link_btn.first] if has_link_pdf else []) + attachment_btn.all()
            elif has_link_pdf:
                logger.info("Download mode: standard")
                download_btn = [pdf_link_btn.first]
            else:
                logger.info("Download mode: attachment")
                download_btn = attachment_btn.all()

            total_btn = len(download_btn)
            if total_btn == 0:
                raise ValueError("No downloadable report file found")
            
            logger.info("Detected %s report file to download", total_btn)

            clean_name = self._clean_filename(patient.name)
            clean_exam = self._clean_filename(patient.exam)
            clean_mrn = self._clean_filename(patient.mrn)
            clean_acc = self._clean_filename(patient.accession)

            for idx, button in enumerate(download_btn, start=1):
                with report_page.expect_download(timeout=15000) as download_info:
                    button.click()

                downloadpw = download_info.value

                # Include accession number in the filename to prevent collisions when the same patient has multiple studies of same modality
                if total_btn > 1:
                    filename = f"{clean_name} ({clean_mrn})-{clean_exam}-{clean_acc} ({idx}).pdf"
                else:
                    filename = f"{clean_name} ({clean_mrn})-{clean_exam}-{clean_acc}.pdf"
            
                download_path = self.download_dir / filename

                try:
                    downloadpw.save_as(download_path)
                except (PermissionError, pwerror) as err:
                    # Translate Windows/OS file-lock error into an actionable message
                    err_text = str(err).upper()
                    if any(k in err_text for k in ("EBUSY", "EPERM", "PERMISSION", "LOCKED")):
                        raise PermissionError("File opened in another application, close it and retry") from err
                    raise

                downloaded_path.append(download_path)
                logger.info("[%s/%s] PDF report saved (accession: %s)", idx, total_btn, patient.accession)

                for popup in extra_popup:
                    self._safe_close(popup)
                extra_popup.clear()

            return downloaded_path

        finally:
            for popup in extra_popup:
                self._safe_close(popup)
            self._safe_close(report_page)

    def _create_share_link(self) -> str:
        """Generate non-expiring public study share link from PACS"""
        logger.info("Generating PACS share link")

        self.page.get_by_role("button", name=re.compile("Share", re.IGNORECASE)).click()
        with self.page.expect_popup(timeout=15000) as share_popup_info:
            self.page.get_by_role("link", name="Via link").click()
        share_page = share_popup_info.value
        
        try:
            share_page.wait_for_load_state("load")

            # Remove default expiration date
            share_page.get_by_role("textbox", name="Set Expiration").click()
            share_page.get_by_title("Clear selection").click()
            share_page.get_by_title("Close the picker").click()

            # Enable required sharing toggle
            share_page.locator("div:nth-child(4) > .switch > .checkmark").click()
            share_page.get_by_role("button", name="Share", exact=True).click()

            link_position = share_page.locator("div.alert-success", has_text="Below is the share link to access the study:")
            pwexpect(link_position).to_be_visible(timeout=10000)
            share_page.wait_for_load_state("load")

            text_position = link_position.inner_text()
            match = re.search(r"https?://\S+", text_position)
            if not match:
                raise ValueError(f"PACS share link not found: {text_position}")

            pacs_link = match.group(0).strip()
            logger.info("PACS share link generated successfully")
            return pacs_link

        finally:
            self._safe_close(share_page)

    def extract_study(self, patient: PatientRecord) -> tuple[list[Path], str]:
        """Run end-to-end extraction"""
        try:
            self._search_accession(patient)
            pdf_path = self._download_reports(patient)
            pacs_link = self._create_share_link()

            logger.info("All data for accession %s successfully extracted", patient.accession)
            return pdf_path, pacs_link

        except Exception:
            # Dismiss any open PACS dropdown/modal to subsequent queue items start cleanly
            try:
                self.page.keyboard.press("Escape")
            except Exception:
                pass
            raise

    def close(self) -> None:
        """Safely close main PACS browser tab"""
        self._safe_close(self.page)

