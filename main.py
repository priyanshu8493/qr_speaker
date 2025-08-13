from fastapi import FastAPI, Request, WebSocket, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
import os
import uuid
import qrcode
import base64
from io import BytesIO
import datetime
from typing import Dict
from celery_worker import record_scan_in_sheets
import redis

# Load environment variables
load_dotenv()

# --- FastAPI App Initialization ---
app = FastAPI()
templates = Jinja2Templates(directory=".") # We'll serve the HTML from the same directory

# Configure CORS to allow the frontend to communicate with the backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust this in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Redis and Global State ---
redis_client = redis.StrictRedis(
    host='localhost', 
    port=6379, 
    db=0, 
    decode_responses=True
)
# A simple dictionary to store active WebSocket connections
websocket_connections: Dict[str, WebSocket] = {}

# --- Pydantic Models ---
class ScanData(BaseModel):
    name: str
    token: str

# --- Security and Token Functions ---
def generate_single_use_token():
    """Generates a unique, short-lived token."""
    token = str(uuid.uuid4())
    # Store the token in Redis with a 5-minute expiration
    redis_client.setex(token, 300, 'valid')
    return token

def validate_and_invalidate_token(token: str):
    """Validates the token and invalidates it if successful."""
    is_valid = redis_client.get(token)
    if is_valid:
        redis_client.delete(token)
        return True
    return False

# --- API Endpoints ---
@app.get("/generate-qr")
async def generate_qr_code():
    """Generates a new, secure QR code with a single-use token."""
    token = generate_single_use_token()
    base_url = "http://localhost:8000/client" # Replace with your deployment URL
    qr_url = f"{base_url}?token={token}"
    
    # Generate QR code image
    img = qrcode.make(qr_url)
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    img_str = base64.b64encode(buffer.getvalue()).decode("utf-8")
    
    return {"qr_url": qr_url, "qr_code": f"data:image/png;base64,{img_str}"}

@app.post("/scan")
async def handle_scan(data: ScanData):
    """
    Handles the frictionless form submission.
    Adds a background task to record the data and sends a real-time notification.
    """
    if not validate_and_invalidate_token(data.token):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired token.")

    # Get credentials from env variables
    spreadsheet_id = os.getenv("SPREADSHEET_ID")
    sheet_name = os.getenv("SHEET_NAME")

    # Dispatch a background task to Celery
    record_scan_in_sheets.delay(data.name, spreadsheet_id, sheet_name)

    # Broadcast to all connected admin WebSocket clients
    for conn in websocket_connections.values():
        await conn.send_text(f"New scan: {data.name}")

    return {"message": "Scan recorded successfully."}

@app.get("/admin", response_class=HTMLResponse)
async def admin_page():
    """Serves the admin page."""
    return templates.TemplateResponse("admin_client.html", {"request": {}})

@app.get("/client", response_class=HTMLResponse)
async def client_page(request: Request):
    """Serves the client page."""
    # The client page is the same HTML file, but its behavior changes based on the URL.
    return templates.TemplateResponse("admin_client.html", {"request": request})

# --- WebSocket Endpoint ---
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Handles WebSocket connections for real-time notifications."""
    await websocket.accept()
    # Use a unique ID for this connection
    connection_id = str(uuid.uuid4())
    websocket_connections[connection_id] = websocket
    print(f"New WebSocket connection: {connection_id}")
    try:
        while True:
            # Keep the connection open by waiting for messages.
            # We don't need to do anything with the message itself.
            await websocket.receive_text()
    except Exception as e:
        print(f"WebSocket disconnected: {connection_id}, Error: {e}")
    finally:
        del websocket_connections[connection_id]
        print(f"WebSocket connection closed: {connection_id}")
