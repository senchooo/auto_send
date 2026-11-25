import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from pacs_extractor import PacsExtractor
from gsheet_manager import SheetManager
from wa_builder import WaBuilder
from models import QueueItem

try:
    import credentials
except ImportError as exc:
    raise RuntimeError('credentials.py not found. create it from credentials_example.py first') from exc

def _process_queue(queue_list: list[QueueItem], bot: PacsExtractor, wa_builder: WaBuilder, sheet_manager: SheetManager) -> tuple[int, int]:
    success_count = 0
    failed_count = 0

    for item in queue_list:
        if bot.is_page_closed:
            print("[STOP] Browser page closed unexpectedly. Remaining queue preserved.")
            break

        print(f"\nProcessing row {item.row_number}: {item.px.name}")

        try:
            _, url_pacs = bot.extracting(item.px)
            wa_url = wa_builder.create_wa_link(px=item.px, link_pacs=url_pacs)
            sheet_manager.mark_success(row_number=item.row_number, px=item.px, wa_url=wa_url)
            success_count += 1
            print(f"Row {item.row_number} updated to spreadsheet")

        except Exception as exc:
            if bot.is_page_closed:
                print(f"[STOP] Browser closed while processing row {item.row_number}: {exc}")
                break

            failed_count += 1
            print(f"Error on row {item.row_number}: {exc}")
            try:
                sheet_manager.mark_error(item.row_number, str(exc))
            except Exception as sheet_exc:
                print(f"Failed to write error status to spreadsheet on row {item.row_number}: {sheet_exc}")

    return success_count, failed_count

def main() -> int:
    base_dir = Path(__file__).resolve().parent
    folder_pdf = base_dir / getattr(credentials, "pdf_folder_name", "hasil_pdf")

    sa_file = str(getattr(credentials, "service_account_file", "") or "").strip()
    sa_path = base_dir / sa_file
    if not sa_file or not sa_path.is_file():
        raise FileNotFoundError(f"Service account file not found: {sa_path}")

    sheet_manager = SheetManager(
        service_acc_path=sa_path,
        spreadsheet_id=credentials.spreadsheet_id,
        worksheet_name=credentials.worksheet_name,
        col_map=credentials.col_map,
        start_row=getattr(credentials, "start_row", 5)
    )

    queue_list = sheet_manager.get_pending_queue()
    if not queue_list:
        print("No pending queue to process.")
        return 0
    
    wa_builder = WaBuilder(message_template=credentials.wa_template)
    headless_mode = getattr(credentials, "headless_mode", False)
        
    with sync_playwright() as pw:
        browser = None
        context = None
        bot = None
            
        try:
            browser = pw.chromium.launch(headless=headless_mode)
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
                print(f"Process canceled because login failed: {exc}")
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
    print(f"\nBatch finished: {success_count} succeeded, {failed_count} failed, {skipped_count} skipped (total {len(queue_list)})")
    return 0 if failed_count == 0 and skipped_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

