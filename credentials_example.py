pacs_url = "https://pacs.example-hospital.com/Login"
pacs_username = "your_pacs_username"
pacs_password = "your_pacs_password"

headless_mode = True
browser_channel = "msedge"

service_account_file = "service_account.json"
spreadsheet_id = "your_google_spreadsheet_id"
worksheet_name = "your_worksheet_name_in_spreadsheet"
pdf_folder_name = "your_folder_name"
start_row = 5
formula_sep = ";"

col_map = {
    "name": 1,
    "rm": 2,
    "exam": 3,
    "time_exam": 4,
    "time_read": 5,
    "accession": 6,
    "wa_number": 7,
    "trigger": 8,
    "status": 9,
    "link_wa": 10
}

wa_template = """
{greeting}, 

{name},

{date_exam},

{exam},

{link_pacs}
"""
