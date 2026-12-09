import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env', override=False)

class Config:
    SECRET_KEY = os.getenv('FLASK_SECRET_KEY', '')
    DATABASE = os.getenv('DATABASE_PATH', str(BASE_DIR / 'instance' / 'skinfix.db'))

    META_ACCESS_TOKEN = os.getenv('META_ACCESS_TOKEN', '')
    META_PHONE_NUMBER_ID = os.getenv('META_PHONE_NUMBER_ID', '')
    META_VERIFY_TOKEN = os.getenv('META_VERIFY_TOKEN', '')
    META_APP_SECRET = os.getenv('META_APP_SECRET', '')
    META_GRAPH_VERSION = os.getenv('META_GRAPH_VERSION', 'v26.0')

    PUBLIC_BASE_URL = os.getenv('PUBLIC_BASE_URL', '').rstrip('/')

    GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '')
    GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '')
    GOOGLE_REDIRECT_URI = os.getenv('GOOGLE_REDIRECT_URI', '')
    GOOGLE_TOKEN_FILE = os.getenv('GOOGLE_TOKEN_FILE', str(BASE_DIR / 'instance' / 'google_token.json'))
    GOOGLE_SHEET_ID = os.getenv('GOOGLE_SHEET_ID', '')
    GOOGLE_SHEET_TAB = os.getenv('GOOGLE_SHEET_TAB', 'Sheet1')
    GOOGLE_CALENDAR_ID = os.getenv('GOOGLE_CALENDAR_ID', 'primary')

    DOCTOR_EMAIL = os.getenv('DOCTOR_EMAIL', '')
    CLINIC_NAME = os.getenv('CLINIC_NAME', 'SkinFix')
    DOCTOR_NAME = os.getenv('DOCTOR_NAME', 'Demo clinician')
    CLINIC_LOCATION = os.getenv('CLINIC_LOCATION', 'Demo clinic')
    CLINIC_TIMINGS = os.getenv('CLINIC_TIMINGS', '03:00 PM–10:00 PM')
    APPOINTMENT_DURATION_MINUTES = int(os.getenv('APPOINTMENT_DURATION_MINUTES', '30'))
    TIMEZONE = os.getenv('TIMEZONE', 'Asia/Karachi')
