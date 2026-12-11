# PACS Web Portal
pacs_url = "https://pacs.example-hospital.com/Login"
pacs_username = "your_pacs_username"
pacs_password = "your_pacs_password"

# Browser Runtime
# Headless_mode: True = run silently in background, False = show browser window
# browser_channel: "msedge" (use built-in Windows Edge), "chrome", or None (bundled Chromium)
headless_mode = True
browser_channel = "msedge"

# Place your google Cloud service account JSON file in the same directory as main.py
service_account_file = "service_account.json"
spreadsheet_id = "your_google_spreadsheet_id"
worksheet_name = "your_worksheet_name_in_spreadsheet"
pdf_folder_name = "pdf_reports"
start_row = 5

# Google Sheets formula argument separator: ";" for Indonesia/EU locales, "," for US locale
formula_sep = ";"

# Based column index mapping (Column A = 1, B = 2, C = 3, ...)
col_map = {
    "name": 1,
    "mrn": 2,
    "exam": 3,
    "exam_time": 4,
    "report_time": 5,
    "accession": 6,
    "whatsapp_number": 7,
    "trigger": 8,
    "status": 9,
    "whatsapp_link": 10
}

# UTC offset in hours (e.g., 7 for WIB / UTC+7, 0 for UTC, -5 for EST)
utc_offset_hours = 7

# Customize time-based greetings to match your hospital local language
greetings = {
    "morning": "Good Morning",
    "midday": "Good Afternoon",
    "afternoon": "Good Afternoon",
    "evening": "Good Evening"
}

# Available placeholder: {greeting}, {name}, {exam_date}, {exam}, {pacs_link}
wa_template = """
{greeting}, 

Dear {name},

Your radiology examination results from {exam_date} are ready:
Examination: {exam}
Imaging & Report Link: {pacs_link}

Thank You.
"""
