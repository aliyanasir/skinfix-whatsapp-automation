import base64
import json
import logging
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path

from flask import current_app, session, url_for
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

log = logging.getLogger(__name__)

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/calendar.events',
    'https://www.googleapis.com/auth/gmail.send',
]


def _client_config():
    return {
        'web': {
            'client_id': current_app.config['GOOGLE_CLIENT_ID'],
            'client_secret': current_app.config['GOOGLE_CLIENT_SECRET'],
            'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
            'token_uri': 'https://oauth2.googleapis.com/token',
            'redirect_uris': [current_app.config['GOOGLE_REDIRECT_URI']],
        }
    }


def google_configured():
    return bool(current_app.config['GOOGLE_CLIENT_ID'] and current_app.config['GOOGLE_CLIENT_SECRET'])


def make_flow(state=None, code_verifier=None, autogenerate_code_verifier=False):
    flow = Flow.from_client_config(
        _client_config(),
        scopes=SCOPES,
        state=state,
        code_verifier=code_verifier,
        autogenerate_code_verifier=autogenerate_code_verifier,
    )
    flow.redirect_uri = current_app.config['GOOGLE_REDIRECT_URI']
    return flow


def authorization_url():
    # Generate a PKCE verifier for this OAuth attempt and keep it in the
    # Flask session so the callback can use the SAME verifier.
    flow = make_flow(autogenerate_code_verifier=True)
    url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        prompt='consent',
    )
    session['google_oauth_state'] = state
    session['google_code_verifier'] = flow.code_verifier
    return url


def save_callback_credentials(full_url):
    state = session.pop('google_oauth_state', None)
    code_verifier = session.pop('google_code_verifier', None)
    flow = make_flow(
        state=state,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.fetch_token(authorization_response=full_url)
    save_credentials(flow.credentials)
    return flow.credentials


def save_credentials(creds):
    token_file = Path(current_app.config['GOOGLE_TOKEN_FILE'])
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding='utf-8')


def get_credentials():
    token_file = Path(current_app.config['GOOGLE_TOKEN_FILE'])
    if not token_file.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        save_credentials(creds)
    return creds if creds.valid else None


def get_services():
    creds = get_credentials()
    if not creds:
        return None
    return {
        'sheets': build('sheets', 'v4', credentials=creds, cache_discovery=False),
        'calendar': build('calendar', 'v3', credentials=creds, cache_discovery=False),
        'gmail': build('gmail', 'v1', credentials=creds, cache_discovery=False),
    }


def append_appointment_to_sheet(appointment):
    services = get_services()
    if not services:
        return None
    values = [[
        appointment['appointment_id'], appointment['patient_name'], appointment['phone'],
        appointment['email'], appointment.get('patient_type') or '', appointment['treatment'],
        appointment['preferred_date'], appointment['preferred_time'], appointment['status'],
        appointment['created_at'],
    ]]
    return services['sheets'].spreadsheets().values().append(
        spreadsheetId=current_app.config['GOOGLE_SHEET_ID'],
        range=f"{current_app.config['GOOGLE_SHEET_TAB']}!A:J",
        valueInputOption='RAW',
        insertDataOption='INSERT_ROWS',
        body={'values': values},
    ).execute()


def _find_sheet_row(services, appointment_id):
    result = services['sheets'].spreadsheets().values().get(
        spreadsheetId=current_app.config['GOOGLE_SHEET_ID'],
        range=f"{current_app.config['GOOGLE_SHEET_TAB']}!A:J",
    ).execute()
    for idx, row in enumerate(result.get('values', []), start=1):
        if row and row[0] == appointment_id:
            return idx
    return None


def update_appointment_in_sheet(appointment):
    services = get_services()
    if not services:
        return None
    row_num = _find_sheet_row(services, appointment['appointment_id'])
    if not row_num:
        return append_appointment_to_sheet(appointment)
    values = [[
        appointment['appointment_id'], appointment['patient_name'], appointment['phone'],
        appointment['email'], appointment.get('patient_type') or '', appointment['treatment'],
        appointment['preferred_date'], appointment['preferred_time'], appointment['status'],
        appointment['created_at'],
    ]]
    return services['sheets'].spreadsheets().values().update(
        spreadsheetId=current_app.config['GOOGLE_SHEET_ID'],
        range=f"{current_app.config['GOOGLE_SHEET_TAB']}!A{row_num}:J{row_num}",
        valueInputOption='RAW', body={'values': values},
    ).execute()


def create_calendar_event(appointment, start_dt):
    services = get_services()
    if not services:
        return None
    end_dt = start_dt + timedelta(minutes=current_app.config['APPOINTMENT_DURATION_MINUTES'])
    event = {
        'summary': f"SkinFix Appointment - {appointment['treatment']} - {appointment['patient_name']}",
        'location': current_app.config['CLINIC_LOCATION'],
        'description': (
            f"Appointment ID: {appointment['appointment_id']}\n"
            f"Patient: {appointment['patient_name']}\n"
            f"Phone: {appointment['phone']}\n"
            f"Email: {appointment['email']}\n"
            f"Treatment: {appointment['treatment']}"
        ),
        'start': {'dateTime': start_dt.isoformat(), 'timeZone': current_app.config['TIMEZONE']},
        'end': {'dateTime': end_dt.isoformat(), 'timeZone': current_app.config['TIMEZONE']},
    }
    return services['calendar'].events().insert(
        calendarId=current_app.config['GOOGLE_CALENDAR_ID'], body=event
    ).execute()


def update_calendar_event(event_id, appointment, start_dt):
    services = get_services()
    if not services or not event_id:
        return None
    end_dt = start_dt + timedelta(minutes=current_app.config['APPOINTMENT_DURATION_MINUTES'])
    event = services['calendar'].events().get(
        calendarId=current_app.config['GOOGLE_CALENDAR_ID'], eventId=event_id
    ).execute()
    event.update({
        'summary': f"SkinFix Appointment - {appointment['treatment']} - {appointment['patient_name']}",
        'start': {'dateTime': start_dt.isoformat(), 'timeZone': current_app.config['TIMEZONE']},
        'end': {'dateTime': end_dt.isoformat(), 'timeZone': current_app.config['TIMEZONE']},
    })
    return services['calendar'].events().update(
        calendarId=current_app.config['GOOGLE_CALENDAR_ID'], eventId=event_id, body=event
    ).execute()


def delete_calendar_event(event_id):
    services = get_services()
    if not services or not event_id:
        return None
    try:
        return services['calendar'].events().delete(
            calendarId=current_app.config['GOOGLE_CALENDAR_ID'], eventId=event_id
        ).execute()
    except Exception as exc:
        log.warning('Calendar deletion failed')
        return None


def send_email(to_email, subject, body):
    services = get_services()
    if not services or not to_email:
        return None
    message = EmailMessage()
    message['To'] = to_email
    message['From'] = 'me'
    message['Subject'] = subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return services['gmail'].users().messages().send(
        userId='me', body={'raw': raw}
    ).execute()
