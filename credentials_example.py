pacs_url = "HERE PACS URL"
pacs_username = "HERE USERNAME PACS"
pacs_password = "HERE PASSWORD PACS"

service_account_file = "service_account.json"
spreadsheet_id = "YOUR ID SPREADSHEET"
worksheet_name = "YOUR WORKSHEET NAME IN SPREADSHEET"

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
HERE {greeting}, {date_exam}, {exam}, and {link_pacs} PATIENT
"""
