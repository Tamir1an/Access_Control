import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = Path(os.getenv("DATA_DIR", BASE / "data"))
DATA.mkdir(parents=True, exist_ok=True)

CAMERA_URL = os.getenv("CAMERA_URL", "http://127.0.0.1:8001")
RECOGNITION_URL = os.getenv("RECOGNITION_URL", "http://127.0.0.1:8002")
RECOGNITION_URLS = [url.strip() for url in os.getenv("RECOGNITION_URLS", RECOGNITION_URL).split(",") if url.strip()]
AUTH_URL = os.getenv("AUTH_URL", "http://127.0.0.1:8003")
TURNSTILE_URL = os.getenv("TURNSTILE_URL", "http://127.0.0.1:8004")
EVENTS_URL = os.getenv("EVENTS_URL", "http://127.0.0.1:8005")
