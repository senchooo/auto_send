import re
from pathlib import Path
from playwright.sync_api import (
    Page, 
    BrowserContext, 
    Error as pwerror,
    TimeoutError as pwtimeout,
    expect as pwexpect
    )

from models import DataPx



class PacsExtractor:
    def __init__(self, context: BrowserContext, username: str, password: str, folder_download: str | Path, url_login: str) -> None:
        self.context = context
        self.username = username
        self.password = password
        self.folder_download = Path(folder_download)
        self.folder_download.mkdir(parents=True, exist_ok=True)
        self.url_login = url_login
        self.page: Page = self.context.new_page()


    @staticmethod
    def _clean_text(text:str) -> str:
        clean_text = re.sub(r'[\\/*?:"<>|]', "-", text)
        return " ".join(clean_text.split())

    @staticmethod
    def _normalize_rm(rm: str) -> str:
        clean = re.sub(r"[^A-Za-z0-9]", "", str(rm)).upper()
        if clean.isdigit():
            return clean.lstrip('0') or "0"
        return clean


    def login(self) -> None:
        print('accessing pacs')

        # check server & internet connection
        try:
            response = self.page.goto(self.url_login, timeout=20000)
            if response and response.status >= 400:
                raise RuntimeError(f"server error: HTTP Status {response.status}")
        except pwtimeout: 
            raise RuntimeError('timeout server')
        except pwerror as err:
            raise RuntimeError(f"failed connect to internet/server: {err.message.splitlines()[0]}")

        # pop up cahe & cookies
        try:
            accept_link = self.page.get_by_role("link", name=re.compile("Accept", re.IGNORECASE))
            accept_btn = self.page.get_by_role("button", name=re.compile("Accept", re.IGNORECASE))
            accept_link.or_(accept_btn).first.click(timeout=5000)
        except pwtimeout:
            pass

        # login
        try:
            print('process login...')
            self.page.get_by_role("textbox", name="Enter your username").fill(self.username, timeout=10000)
            self.page.get_by_role("textbox", name="Enter your password").fill(self.password, timeout=10000)
            self.page.get_by_role("button", name=re.compile("Sign In", re.IGNORECASE)).click()
        except pwerror as err:
            raise RuntimeError(f"no login form found: {err.message.splitlines()[0]}")

        # verify dashboard loaded
        try:
            accesion_column = self.page.get_by_role("textbox", name="Accession No.")
            pwexpect(accesion_column).to_be_visible(timeout=15000)
            print('login success')
        except AssertionError:
            raise RuntimeError("login failed, check username or password or server error")
        

    def _search_accession(self, px: DataPx) -> None:
        print(f'searching accession {px.accession}...')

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
        except AssertionError:
            raise ValueError(f"accession {px.accession} not found")

        lines = self.page.locator("tbody tr")
        try:
            pwexpect(lines).to_have_count(1, timeout=5000)
        except AssertionError:
            line_count = lines.count()
            raise ValueError(f"found {line_count} result, expected one result only for accession {px.accession}. cannot continue")

        row = lines.first
        actual_accession = (row.locator('td[data-title="Accession No."]').inner_text().strip())
        if actual_accession != px.accession:
            raise ValueError(f"accession {px.accession} not found (closest match: {actual_accession})")

        pacs_rm = row.locator('td[data-title="Patient ID"]').inner_text().strip()
        if not pacs_rm or self._normalize_rm(pacs_rm) != self._normalize_rm(px.rm):
            raise ValueError(f"RM mismatch (Sheet: {px.rm} vs PACS: {pacs_rm or 'empety'})")
        
        print('accession found, start extracting data...')

        exam_data = row.locator('td[data-title="Study Date"]')
        px.date_exam = exam_data.inner_text().strip()

        time_data = row.locator('td[data-title="Study Time"]')
        px.time_exam = time_data.inner_text().strip()

        self.page.wait_for_load_state("load")
        row.get_by_role("cell").first.click()


    def _download_pdf(self, px: DataPx) -> list[Path]:
        print('downloading pdf report...')

        show_report_btn = self.page.get_by_role("link", name=re.compile("Show Report", re.IGNORECASE))
        try:
            with self.page.expect_popup(timeout=8000) as page1_info:
                show_report_btn.click(timeout=4000)
        except pwtimeout:
            raise ValueError("Report not available yet")
        page_report = page1_info.value

        extra_popup: list[Page] = []
        page_report.on("popup", lambda popup: extra_popup.append(popup))

        download_list: list[Path] = []

        try:
            page_report.wait_for_load_state("load")

            btn_link_pdf = page_report.get_by_role("link", name=re.compile("Download PDF", re.IGNORECASE))
            btn_download = page_report.locator("div.panel-body").get_by_role("button", name=re.compile("Download", re.IGNORECASE))

            pwexpect(btn_link_pdf.or_(btn_download).first).to_be_visible(timeout=15000)

            try:
                page_report.wait_for_load_state("networkidle", timeout=3000)
            except Exception:
                pass

            inserted_cell = page_report.locator("td", has_text=re.compile("Report Inserted", re.IGNORECASE)).locator("xpath=following-sibling::td[1]")

            if inserted_cell.count() > 0:
                raw_inserted = inserted_cell.first.inner_text().strip()
                match_time = re.search(r"\d{1,2}:\d{2}", raw_inserted)
                px.time_read = match_time.group(0) if match_time else "-"

            special_exam = "cardiac" in px.exam.strip().lower()
            has_link_pdf = btn_link_pdf.count() > 0 and btn_link_pdf.first.is_visible()

            if special_exam:
                print('with special exam')
                all_btn = ([btn_link_pdf.first] if has_link_pdf else []) + btn_download.all()
            elif has_link_pdf:
                print('with download pdf')
                all_btn = [btn_link_pdf.first]
            else:
                print('all download button')
                all_btn = btn_download.all()

            total_btn = len(all_btn)
            print(f'detected {total_btn} report files to download')

            clean_name = self._clean_text(px.name)
            exam_name = self._clean_text(px.exam)
            clean_rm = self._clean_text(px.rm)
            clean_acc = self._clean_text(px.accession)

            for idx, button in enumerate(all_btn, start=1):
                with page_report.expect_download(timeout=15000) as download_info:
                        button.click()

                downloadpw = download_info.value

                if total_btn > 1:
                    filename = f"{clean_name} ({clean_rm})-{exam_name}-{clean_acc} ({idx}).pdf"
                else:
                    filename = f"{clean_name} ({clean_rm})-{exam_name}-{clean_acc}.pdf"
            
                download_path = self.folder_download/filename

                try:
                    downloadpw.save_as(download_path)
                except (PermissionError, pwerror) as err:
                    err_text = str(err).upper()
                    if any(k in err_text for k in ("EBUSY", "EPERM", "PERMISSION", "LOCKED")):
                        raise PermissionError(f"File opened in another application, close it first")
                    raise

                download_list.append(download_path)

                print(f'[{idx}/{total_btn}]pdf report saved to {download_path}')

                for popup in extra_popup:
                    try:
                        if not popup.is_closed():
                            popup.close()
                    except pwerror:
                        pass
                extra_popup.clear()

            return download_list

        finally:
            for popup in extra_popup:
                try:
                    if not popup.is_closed():
                        popup.close()
                except pwerror:
                    pass
            try:
                if not page_report.is_closed():
                    page_report.close()
            except pwerror:
                pass


    def _create_link(self) -> str:
        print('create link pacs...')

        self.page.get_by_role("button", name=re.compile("Share", re.IGNORECASE)).click()
        with self.page.expect_popup() as page2_info:
            self.page.get_by_role("link", name="Via link").click()
        page_share = page2_info.value
        page_share.wait_for_load_state("load")

        try:
            page_share.get_by_role("textbox", name="Set Expiration").click()
            page_share.get_by_title("Clear selection").click()
            page_share.get_by_title("Close the picker").click()

            page_share.locator("div:nth-child(4) > .switch > .checkmark").click()
            page_share.get_by_role ("button", name="Share", exact=True).click()

            link_position = page_share.locator("div.alert-success", has_text="Below is the share link to access the study:")
            pwexpect(link_position).to_be_visible(timeout=10000)
            page_share.wait_for_load_state("load")

            position = link_position.inner_text()
            match = re.search(r"https?://\S+", position)
            if not match:
                raise ValueError(f"Link pacs not found: {position}")

            link_pacs = match.group(0).strip()
            print(f"link pacs found {link_pacs}")
            return link_pacs

        finally:
            if not page_share.is_closed():
                page_share.close()


    def extracting(self, px: DataPx) -> tuple[list[Path], str]:
        try:
            self._search_accession(px)
            path_pdf = self._download_pdf(px)
            link_pacs = self._create_link()

            print(f"all data px {px.accession} successfully extract")

            return path_pdf, link_pacs

        except Exception:
            try:
                self.page.keyboard.press("Escape")
            except Exception:
                pass
            raise


    def close(self) -> None:
        if not self.page.is_closed():
            self.page.close()

