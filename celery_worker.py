from celery import Celery
import os
from dotenv import load_dotenv
from sheets_service import append_row_to_sheet

load_dotenv()

# Initialize Celery with Redis as the broker and backend
celery_app = Celery(
    'tasks',
    broker=os.getenv("CELERY_BROKER_URL"),
    backend=os.getenv("CELERY_RESULT_BACKEND")
)

@celery_app.task
def record_scan_in_sheets(name: str, spreadsheet_id: str, sheet_name: str):
    """A background task to record a scan event in Google Sheets."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    row_data = [name, timestamp]
    print(f"Attempting to write to Google Sheet: {row_data}")
    result = append_row_to_sheet(spreadsheet_id, sheet_name, row_data)
    if result:
        print(f"Successfully wrote to Google Sheet. Updated rows: {result.get('updates').get('updatedRows')}")
    else:
        print("Failed to write to Google Sheet.")
