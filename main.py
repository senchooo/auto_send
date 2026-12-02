import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from pacs_extractor import PacsExtractor
from gsheet_manager import SheetManager
from wa_builder import WaBuilder
from models import QueueItem

logger = logging.getLogger(__name__)


def setup_logging(base_dir: Path) -> None:
    log_dir = base_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "app.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
        handler.close()

    file_formatter = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8"
    )
    file_handler.setFormatter(file_formatter)

    console_formatter = logging.Formatter("[%(levelname)s] %(message)s")
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(console_formatter)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("google").setLevel(logging.WARNING)


def _process_queue(queue_list: list[QueueItem], bot: PacsExtractor, wa_builder: WaBuilder, sheet_manager: SheetManager) -> tuple[int, int]:
    success_count = 0
    failed_count = 0

    for item in queue_list:
        if bot.is_page_closed:
            logger.error("[STOP] Browser page closed unexpectedly. Remaining queue preserved.")
            break

        logger.info("Processing row %s (accession: %s)", item.row_number, item.px.accession)

        try:
            _, url_pacs = bot.extracting(item.px)
            wa_url = wa_builder.create_wa_link(px=item.px, link_pacs=url_pacs)
            sheet_manager.mark_success(row_number=item.row_number, px=item.px, wa_url=wa_url)
            success_count += 1
            logger.info("Row %s updated to spreadsheet", item.row_number)

        except Exception as exc:
            if bot.is_page_closed:
                logger.error("[STOP] Browser closed while processing row %s: %s", item.row_number, exc)
                break

            failed_count += 1
            logger.error("Error on row %s: %s", item.row_number, exc)
            try:
                sheet_manager.mark_error(item.row_number, str(exc))
            except Exception as sheet_exc:
                logger.error("Failed to write error status to spreadsheet on row %s: %s", item.row_number, sheet_exc)

    return success_count, failed_count


def main() -> int:
    try:
        import credentials
    except ImportError as exc:
        raise RuntimeError("credentials.py not found. create it from credentials_example.py first") from exc

    base_dir = Path(__file__).resolve().parent
    pdf_folder_name = str(getattr(credentials, "pdf_folder_name", "") or "").strip() or "hasil_pdf"
    folder_pdf = base_dir / pdf_folder_name

    sa_file = str(getattr(credentials, "service_account_file", "") or "").strip()
    sa_path = base_dir / sa_file
    if not sa_file or not sa_path.is_file():
        raise FileNotFoundError(f"Service account file not found: {sa_path}")

    sheet_manager = SheetManager(
        service_acc_path=sa_path,
        spreadsheet_id=credentials.spreadsheet_id,
        worksheet_name=credentials.worksheet_name,
        col_map=credentials.col_map,
        start_row=getattr(credentials, "start_row", 5),
        formula_sep=getattr(credentials, "formula_sep", ";")
    )

    queue_list = sheet_manager.get_pending_queue()
    if not queue_list:
        logger.info("No pending queue to process.")
        return 0
    
    wa_builder = WaBuilder(message_template=credentials.wa_template)
    headless_mode = bool(getattr(credentials, "headless_mode", True))
    browser_channel = str(getattr(credentials, "browser_channel", "") or "").strip() or None
        
    with sync_playwright() as pw:
        browser = None
        context = None
        bot = None
            
        try:
            logger.info("Launch Browser (headless=%s, channel=%s)", headless_mode, browser_channel or "bundled-chromium")
            browser = pw.chromium.launch(headless=headless_mode, channel=browser_channel)
            context = browser.new_context()    
            bot = PacsExtractor(
                context=context,
                url_login=credentials.pacs_url,
                username=credentials.pacs_username,
                password=credentials.pacs_password,
                folder_download=folder_pdf
            )
            
            try:
                bot.login()
            except Exception as exc:
                logger.error("Process canceled because login failed: %s", exc)
                return 1

            success_count, failed_count = _process_queue(queue_list=queue_list, bot=bot, wa_builder=wa_builder, sheet_manager=sheet_manager)

        finally:
            for resource in (bot, context, browser):
                if resource is not None:
                    try:
                        resource.close()
                    except Exception:
                        pass
                        
    skipped_count = len(queue_list) - (success_count + failed_count)
    logger.info("Batch finished: %s succeeded, %s failed, %s skipped (total %s)", success_count, failed_count, skipped_count, len(queue_list))
    return 0 if failed_count == 0 and skipped_count == 0 else 1


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent
    setup_logging(base_dir)
    logger.info("Starting auto_send session")

    try:
        exit_code = main()
    except Exception:
        logger.exception("Fatal error terminated the program")
        exit_code = 1

    logger.info("Session ended with exit code %s", exit_code)
    sys.exit(exit_code)

