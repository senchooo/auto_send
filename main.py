from pathlib import Path
from playwright.sync_api import sync_playwright

from pacs_extractor import PacsExtractor
from gsheet_manager import SheetManager
from wa_builder import WaBuilder


try:
    import credentials
except ImportError:
    raise RuntimeError('credentials file cant open, create it first')


def main() -> None:
    base_dir = Path(__file__).resolve().parent
    folder_pdf = base_dir/"hasil_pdf"
    sa_path = base_dir/credentials.service_account_file

    sheet_manager = SheetManager(
        service_acc_path=sa_path,
        spreadsheet_id=credentials.spreadsheet_id,
        worksheet_name=credentials.worksheet_name,
        col_map=credentials.col_map
    )

    queue_list = sheet_manager.get_pending_queue()

    if not queue_list:
        print("no pending queue to process.")
    else:
        wa_builder = WaBuilder(message_template=credentials.wa_template)
        
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=False)
            context = browser.new_context()
            
            bot = PacsExtractor(
                context = context,
                url_login = credentials.pacs_url,
                username = credentials.pacs_username,
                password = credentials.pacs_password,
                folder_download = folder_pdf
            )
            
            try:
                bot.login()

                for item in queue_list:
                    print(f"Processing row {item.row_number}: {item.px.name}")
                    
                    try:
                        file_pdf, url_pacs = bot.extracting(item.px)
                        wa_url = wa_builder.create_wa_link(px=item.px, link_pacs=url_pacs)
                        sheet_manager.mark_success(row_number=item.row_number, px=item.px, wa_url=wa_url) 
                        print(f"row {item.row_number} updated to spreadsheet")
                    
                    except Exception as e:
                        print(f"error on row{item.row_number}: {e}")
                        sheet_manager.mark_error(item.row_number, str(e))
            
            except Exception as e:
                print(f"procese canceled because login failed: {e}")
            
            finally:
                bot.close()
                context.close()
                browser.close()



if __name__ == "__main__":
    main()



