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

from models import DataPx

logger = logging.getLogger(__name__)


class PacsExtractor:
    SPECIAL_EXAM_KEYWORDS = ("cardiac",)

    def __init__(self, context: BrowserContext, username: str, password: str, folder_download: str | Path, url_login: str) -> None:
        if not url_login or not username or not password:
            raise ValueError("PACS url_login, username, and password are required")

        self.context = context
        self.username = username
        self.password = password
        self.folder_download = Path(folder_download)
        self.folder_download.mkdir(parents=True, exist_ok=True)
        self.url_login = url_login
        self.page: Page = self.context.new_page()

    @property
    def is_page_closed(self) -> bool:
        return self.page.is_closed()
    
    @staticmethod
    def _clean_filename(text: str) -> str:
        cleaned = re.sub(r'[\\/*?:"<>|]', "-", str(text or ""))
        return " ".join(cleaned.split()).rstrip(". ")

    @staticmethod
    def _first_error_line(err: pwerror) -> str:
        lines = (err.message or str(err)).splitlines()
        return lines[0] if lines else "Unknown Playwright error"

    @staticmethod
    def _safe_close(page: Page) -> None:
        try:
            if not page.is_closed():
                page.close()
        except pwerror:
            pass

    def login(self) -> None:
        logger.info('Accessing PACS...')

        # Check server & internet connection
        try:
            response = self.page.goto(self.url_login, timeout=20000)
            if response and response.status >= 400:
                raise RuntimeError(f"Server error: HTTP Status {response.status}")
        except pwtimeout as err: 
            raise RuntimeError('Server timeout') from err
        except pwerror as err:
            raise RuntimeError(f"Failed to connect to internet/server: {self._first_error_line(err)}") from err

        # Pop-up cache & cookies
        try:
            accept_link = self.page.get_by_role("link", name=re.compile("Accept", re.IGNORECASE))
            accept_btn = self.page.get_by_role("button", name=re.compile("Accept", re.IGNORECASE))
            accept_link.or_(accept_btn).first.click(timeout=5000)
        except pwtimeout:
            pass

        # login
        try:
            logger.info('Processing login...')
            self.page.get_by_role("textbox", name="Enter your username").fill(self.username, timeout=10000)
            self.page.get_by_role("textbox", name="Enter your password").fill(self.password, timeout=10000)
            self.page.get_by_role("button", name=re.compile("Sign In", re.IGNORECASE)).click()
        except pwerror as err:
            raise RuntimeError(f"No login form found: {self._first_error_line(err)}") from err

        # Verify dashboard loaded
        try:
            accession_column = self.page.get_by_role("textbox", name="Accession No.")
            pwexpect(accession_column).to_be_visible(timeout=15000)
            logger.info("Login success")
        except AssertionError as err:
            raise RuntimeError("Login failed, check username, password or server status") from err

    def _search_accession(self, px: DataPx) -> None:
        logger.info("Searching accession %s...", px.accession)

        search_box = self.page.get_by_role("textbox", name="Accession No.")
        search_box.clear()
        search_box.fill(px.accession)
        self.page.get_by_role("button", name=re.compile("Search", re.IGNORECASE)).click()

        self.page.wait_for_load_state("load")
        try:
            self.page.wait_for_load_state("networkidle", timeout=5000)
        except pwtimeout:
            pass

        matching_cells = self.page.locator('td[data-title="Accession No."]', has_text=px.accession)
        try:
            pwexpect(matching_cells.first).to_be_visible(timeout=8000)
        except AssertionError as err:
            raise ValueError(f"Accession {px.accession} not found") from err

        lines = self.page.locator("tbody tr")
        try:
            pwexpect(lines).to_have_count(1, timeout=5000)
        except AssertionError as err:
            line_count = lines.count()
            raise ValueError(f"Found {line_count} results, expected one result only for accession {px.accession}. Cannot continue") from err

        row = lines.first
        actual_accession = row.locator('td[data-title="Accession No."]').inner_text().strip()
        if actual_accession != px.accession:
            raise ValueError(f"Accession {px.accession} not found (closest match: {actual_accession})")

        pacs_rm = row.locator('td[data-title="Patient ID"]').inner_text().strip()
        if not pacs_rm or DataPx.normalize_rm(pacs_rm) != px.normalized_rm:
            raise ValueError(f"RM mismatch (Sheet: {px.rm or 'empty'} vs PACS: {pacs_rm or 'empty'})")
        
        logger.info('Accession & RM verified, start extracting data...')

        px.date_exam = row.locator('td[data-title="Study Date"]').inner_text().strip()
        px.time_exam = row.locator('td[data-title="Study Time"]').inner_text().strip()

        self.page.wait_for_load_state("load")
        row.get_by_role("cell").first.click()

    def _download_pdf(self, px: DataPx) -> list[Path]:
        logger.info("Downloading PDF report...")

        show_report_btn = self.page.get_by_role("link", name=re.compile("Show Report", re.IGNORECASE))
        try:
            with self.page.expect_popup(timeout=8000) as page1_info:
                show_report_btn.click(timeout=4000)
        except pwtimeout as err:
            raise ValueError("Report not available yet") from err
        page_report = page1_info.value

        extra_popup: list[Page] = []
        page_report.on("popup", extra_popup.append)

        download_list: list[Path] = []

        try:
            page_report.wait_for_load_state("load")

            btn_link_pdf = page_report.get_by_role("link", name=re.compile("Download PDF", re.IGNORECASE))
            btn_download = page_report.locator("div.panel-body").get_by_role("button", name=re.compile("Download", re.IGNORECASE))

            pwexpect(btn_link_pdf.or_(btn_download).first).to_be_visible(timeout=15000)

            try:
                page_report.wait_for_load_state("networkidle", timeout=3000)
            except pwtimeout:
                pass

            inserted_cell = page_report.locator("td", has_text=re.compile("Report Inserted", re.IGNORECASE)).locator("xpath=following-sibling::td[1]")

            if inserted_cell.count() > 0:
                raw_inserted = inserted_cell.first.inner_text().strip()
                match_time = re.search(r"\d{1,2}:\d{2}", raw_inserted)
                px.time_read = match_time.group(0) if match_time else "-"
            else:
                px.time_read = "-"

            exam_lower = px.exam.lower()
            special_exam = any(k in exam_lower for k in self.SPECIAL_EXAM_KEYWORDS)
            has_link_pdf = btn_link_pdf.first.is_visible()

            if special_exam:
                logger.info("Mode: special exam (link PDF + attachment panel)")
                all_btn = ([btn_link_pdf.first] if has_link_pdf else []) + btn_download.all()
            elif has_link_pdf:
                logger.info("Mode: standard PDF link")
                all_btn = [btn_link_pdf.first]
            else:
                logger.info("Mode: attachment panel buttons")
                all_btn = btn_download.all()

            total_btn = len(all_btn)
            if total_btn == 0:
                raise ValueError("No downloadable report file found")
            
            logger.info("Detected %s report file to download", total_btn)

            clean_name = self._clean_filename(px.name)
            exam_name = self._clean_filename(px.exam)
            clean_rm = self._clean_filename(px.rm)
            clean_acc = self._clean_filename(px.accession)

            for idx, button in enumerate(all_btn, start=1):
                with page_report.expect_download(timeout=15000) as download_info:
                    button.click()

                downloadpw = download_info.value

                if total_btn > 1:
                    filename = f"{clean_name} ({clean_rm})-{exam_name}-{clean_acc} ({idx}).pdf"
                else:
                    filename = f"{clean_name} ({clean_rm})-{exam_name}-{clean_acc}.pdf"
            
                download_path = self.folder_download / filename

                try:
                    downloadpw.save_as(download_path)
                except (PermissionError, pwerror) as err:
                    err_text = str(err).upper()
                    if any(k in err_text for k in ("EBUSY", "EPERM", "PERMISSION", "LOCKED")):
                        raise PermissionError("File opened in another application, close it first") from err
                    raise

                download_list.append(download_path)
                logger.info("[%s/%s] PDF report saved (accession: %s)", idx, total_btn, px.accession)

                for popup in extra_popup:
                    self._safe_close(popup)
                extra_popup.clear()

            return download_list

        finally:
            for popup in extra_popup:
                self._safe_close(popup)
            self._safe_close(page_report)

    def _create_link(self) -> str:
        logger.info("Creating PACS share link...")

        self.page.get_by_role("button", name=re.compile("Share", re.IGNORECASE)).click()
        with self.page.expect_popup(timeout=15000) as page2_info:
            self.page.get_by_role("link", name="Via link").click()
        page_share = page2_info.value
        
        try:
            page_share.wait_for_load_state("load")

            page_share.get_by_role("textbox", name="Set Expiration").click()
            page_share.get_by_title("Clear selection").click()
            page_share.get_by_title("Close the picker").click()

            page_share.locator("div:nth-child(4) > .switch > .checkmark").click()
            page_share.get_by_role("button", name="Share", exact=True).click()

            link_position = page_share.locator("div.alert-success", has_text="Below is the share link to access the study:")
            pwexpect(link_position).to_be_visible(timeout=10000)
            page_share.wait_for_load_state("load")

            position = link_position.inner_text()
            match = re.search(r"https?://\S+", position)
            if not match:
                raise ValueError(f"PACS link not found: {position}")

            link_pacs = match.group(0).strip()
            logger.info("PACS share link generated successfully")
            return link_pacs

        finally:
            self._safe_close(page_share)

    def extracting(self, px: DataPx) -> tuple[list[Path], str]:
        try:
            self._search_accession(px)
            path_pdf = self._download_pdf(px)
            link_pacs = self._create_link()

            logger.info("All data for accession %s successfully extracted", px.accession)
            return path_pdf, link_pacs

        except Exception:
            try:
                self.page.keyboard.press("Escape")
            except Exception:
                pass
            raise

    def close(self) -> None:
        self._safe_close(self.page)

