import logging
import re
import time as time_module
import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo

from dateutil import parser as date_parser
from flask import current_app

from db import (
    add_urgent_request,
    create_appointment,
    get_appointment,
    get_session,
    latest_active_appointment,
    reset_session,
    update_appointment,
    update_session,
)
from google_services import (
    append_appointment_to_sheet,
    create_calendar_event,
    delete_calendar_event,
    send_email,
    update_appointment_in_sheet,
    update_calendar_event,
)
from whatsapp import send_buttons, send_image, send_list, send_text

log = logging.getLogger(__name__)

TREATMENTS = {
    'ACNE_TREATMENT': 'Acne Treatment',
    'CHEMICAL_PEEL': 'Chemical Peel',
    'HYDRAFACIAL': 'HydraFacial',
    'MICRONEEDLING': 'Microneedling',
    'BOTOX': 'Botox',
    'DERMAL_FILLERS': 'Dermal Fillers',
}

MAIN_ROWS = [
    ('BOOK_APPOINTMENT', 'Book Appointment', 'Schedule a new appointment'),
    ('MANAGE_APPOINTMENT', 'Manage Appointment', 'View, reschedule or cancel'),
    ('URGENT_APPOINTMENT', 'Urgent Appointment', 'Send an urgent request'),
    ('TREATMENTS_PRICING', 'Treatments & Pricing', 'View demo treatment options'),
    ('ABOUT_CLINIC', 'About the Clinic', 'Doctor profile'),
    ('QUALIFICATIONS', 'Qualifications', 'Professional qualifications'),
    ('LOCATION_TIMINGS', 'Location & Timings', 'Clinic address and hours'),
]


WELCOME_TEXT = "Welcome to the SkinFix appointment demo. Please select an option below."

# Pending menu delivery is scoped to one running process.
_PENDING_DELIVERY = {}


def _message_id(result):
    try:
        return result['messages'][0]['id']
    except (TypeError, KeyError, IndexError):
        return None


def _send_menu_list(phone):
    result = send_list(
        phone,
        'Choose an option:',
        'View Options',
        'SkinFix Menu',
        MAIN_ROWS,
        'SkinFix',
    )
    log.info('Main menu sent')
    return result


def _send_welcome(phone):
    result = send_text(phone, WELCOME_TEXT)
    message_id = _message_id(result)
    if message_id:
        _PENDING_DELIVERY[message_id] = ('menu', phone)
        log.info('Waiting for welcome delivery before menu: %s', message_id)
    else:
        # Fallback only if Meta does not return a message id.
        time_module.sleep(1.5)
        _send_menu_list(phone)
    return result


def send_main_menu(phone):
    return _send_welcome(phone)


def handle_delivery_status(message_id, status, recipient_id=None):
    """Advance the opening sequence only after Meta confirms delivery."""
    status = (status or '').lower()
    if status not in {'delivered', 'read'}:
        return False

    pending = _PENDING_DELIVERY.pop(message_id, None)
    if not pending:
        return False

    next_action, phone = pending
    phone = phone or recipient_id
    log.info('Delivery status %s for %s; next=%s', status, message_id, next_action)

    if next_action == 'welcome':
        _send_welcome(phone)
    elif next_action == 'menu':
        _send_menu_list(phone)
    return True


def _back_button(phone, text):
    send_buttons(phone, text, [('BACK_MAIN', 'Main Menu')])


def _appointment_summary(appt):
    return (
        f"Appointment ID: {appt['appointment_id']}\n"
        f"Name: {appt['patient_name']}\n"
        f"Treatment: {appt['treatment']}\n"
        f"Date: {appt['preferred_date']}\n"
        f"Time: {appt['preferred_time']}\n"
        f"Status: {appt['status']}"
    )


def _parse_datetime(date_text, time_text):
    date_obj = datetime.strptime(date_text, '%d/%m/%Y').date()
    parsed_time = date_parser.parse(time_text, fuzzy=True).time().replace(second=0, microsecond=0)
    tz = ZoneInfo(current_app.config['TIMEZONE'])
    return datetime.combine(date_obj, parsed_time, tzinfo=tz)


def _validate_date(date_text):
    try:
        dt = datetime.strptime(date_text, '%d/%m/%Y').date()
    except ValueError:
        return False, 'Please enter the date in DD/MM/YYYY format.'
    today = datetime.now(ZoneInfo(current_app.config['TIMEZONE'])).date()
    if dt < today:
        return False, 'Please choose today or a future date.'
    return True, None


def _validate_time(date_text, time_text):
    try:
        start = _parse_datetime(date_text, time_text)
    except Exception:
        return False, 'Please enter a valid time, for example 4:30 PM.'
    if not (time(15, 0) <= start.time() < time(22, 0)):
        return False, 'Please choose a time between 3:00 PM and 10:00 PM.'
    return True, None


def _valid_email(value):
    return bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value or ''))


def _safe_google(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except Exception:
        log.error('Google integration step failed: %s', getattr(action, '__name__', action))
        return None


def handle_message(phone, message):
    message = (message or '').strip()
    upper = message.upper()
    session = get_session(phone)

    if upper in {'HI', 'HELLO', 'START', 'MENU', 'BACK_MAIN'}:
        reset_session(phone)
        send_main_menu(phone)
        return

    step = session['current_step']

    if step == 'main_menu':
        return _handle_main(phone, upper)
    if step == 'booking_patient_type':
        return _handle_patient_type(phone, upper)
    if step == 'booking_name':
        update_session(phone, patient_name=message, current_step='booking_email')
        send_text(phone, 'Please enter your email address.')
        return
    if step == 'booking_email':
        if not _valid_email(message):
            send_text(phone, 'Please enter a valid email address, for example name@example.org.')
            return
        update_session(phone, email=message, current_step='booking_treatment')
        send_list(
            phone,
            'Please select the treatment you are interested in:',
            'Select Treatment',
            'Treatments',
            [(k, v, '') for k, v in TREATMENTS.items()],
        )
        return
    if step == 'booking_treatment':
        if upper not in TREATMENTS:
            send_text(phone, 'Please select a treatment from the list.')
            return
        update_session(phone, treatment=TREATMENTS[upper], current_step='booking_date')
        send_text(phone, 'Please enter your preferred appointment date (DD/MM/YYYY).')
        return
    if step == 'booking_date':
        ok, err = _validate_date(message)
        if not ok:
            send_text(phone, err)
            return
        update_session(phone, preferred_date=message, current_step='booking_time')
        send_text(phone, 'Please enter your preferred appointment time (for example 4:30 PM).')
        return
    if step == 'booking_time':
        ok, err = _validate_time(session['preferred_date'], message)
        if not ok:
            send_text(phone, err)
            return
        update_session(phone, preferred_time=message, current_step='booking_confirm')
        s = get_session(phone)
        send_buttons(
            phone,
            'Please confirm your appointment:\n\n'
            f"Name: {s['patient_name']}\nTreatment: {s['treatment']}\n"
            f"Date: {s['preferred_date']}\nTime: {s['preferred_time']}",
            [('CONFIRM_BOOKING', 'Confirm Booking'), ('CANCEL_BOOKING', 'Cancel')],
        )
        return
    if step == 'booking_confirm':
        if upper == 'CONFIRM_BOOKING':
            return _confirm_booking(phone)
        if upper == 'CANCEL_BOOKING':
            reset_session(phone)
            _back_button(phone, 'Booking cancelled. No appointment was created.')
            return
        send_text(phone, 'Please use the Confirm Booking or Cancel button.')
        return
    if step == 'manage_menu':
        return _handle_manage(phone, upper)
    if step == 'manage_reschedule_date':
        ok, err = _validate_date(message)
        if not ok:
            send_text(phone, err)
            return
        update_session(phone, preferred_date=message, current_step='manage_reschedule_time')
        send_text(phone, 'Please enter the new appointment time (for example 5:00 PM).')
        return
    if step == 'manage_reschedule_time':
        return _finish_reschedule(phone, message)
    if step == 'urgent_issue':
        add_urgent_request(phone, message)
        body = f"Urgent SkinFix request\n\nPatient WhatsApp: {phone}\nMessage: {message}"
        _safe_google(send_email, current_app.config['DOCTOR_EMAIL'], 'Urgent SkinFix appointment request', body)
        reset_session(phone)
        _back_button(phone, 'Your urgent request has been recorded locally. Clinic follow-up is unconfirmed. If this is a medical emergency, please seek immediate emergency care.')
        return

    reset_session(phone)
    send_main_menu(phone)


def _handle_main(phone, upper):
    if upper == 'BOOK_APPOINTMENT':
        update_session(phone, current_step='booking_patient_type')
        send_buttons(
            phone,
            'Are you a new or existing patient?',
            [('NEW_PATIENT', 'New Patient'), ('EXISTING_PATIENT', 'Existing Patient'), ('BACK_MAIN', 'Main Menu')],
        )
    elif upper == 'MANAGE_APPOINTMENT':
        update_session(phone, current_step='manage_menu')
        send_buttons(
            phone,
            'What would you like to do with your appointment?',
            [('MANAGE_VIEW', 'View'), ('MANAGE_RESCHEDULE', 'Reschedule'), ('MANAGE_CANCEL', 'Cancel')],
        )
    elif upper == 'URGENT_APPOINTMENT':
        update_session(phone, current_step='urgent_issue')
        send_text(phone, 'Please briefly describe the urgent issue and the clinic will be notified.')
    elif upper == 'TREATMENTS_PRICING':
        text = 'Demo treatment options:\n' + '\n'.join(f'• {v}' for v in TREATMENTS.values())
        text += '\n\nPricing is confirmed by the clinic after assessment/consultation.'
        _back_button(phone, text)
    elif upper == 'ABOUT_CLINIC':
        _back_button(
            phone,
            'SkinFix is a fictional appointment automation demo.'
        )
    elif upper == 'QUALIFICATIONS':
        _back_button(
            phone,
            'This demo does not list clinician credentials.'
        )
    elif upper == 'LOCATION_TIMINGS':
        _back_button(
            phone,
            f"Location: {current_app.config['CLINIC_LOCATION']}\n\nTimings: {current_app.config['CLINIC_TIMINGS']}"
        )
    else:
        send_main_menu(phone)


def _handle_patient_type(phone, upper):
    if upper == 'NEW_PATIENT':
        update_session(phone, patient_type='new', current_step='booking_name')
        send_text(phone, 'Please enter your full name.')
    elif upper == 'EXISTING_PATIENT':
        update_session(phone, patient_type='existing', current_step='booking_name')
        send_text(phone, 'Please enter your full name.')
    else:
        send_buttons(
            phone,
            'Please choose New Patient, Existing Patient, or Main Menu.',
            [('NEW_PATIENT', 'New Patient'), ('EXISTING_PATIENT', 'Existing Patient'), ('BACK_MAIN', 'Main Menu')],
        )


def _confirm_booking(phone):
    s = get_session(phone)
    appointment_id = f"SF-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    data = {
        'appointment_id': appointment_id,
        'phone': phone,
        'patient_name': s['patient_name'],
        'email': s['email'],
        'patient_type': s['patient_type'],
        'treatment': s['treatment'],
        'preferred_date': s['preferred_date'],
        'preferred_time': s['preferred_time'],
        'status': 'Confirmed',
    }
    appt = create_appointment(data)
    start_dt = _parse_datetime(appt['preferred_date'], appt['preferred_time'])
    event = _safe_google(create_calendar_event, appt, start_dt)
    if event and event.get('id'):
        appt = update_appointment(appointment_id, calendar_event_id=event['id'])
    _safe_google(append_appointment_to_sheet, appt)

    patient_body = (
        f"Your SkinFix appointment is confirmed.\n\n{_appointment_summary(appt)}\n\n"
        f"Location: {current_app.config['CLINIC_LOCATION']}"
    )
    doctor_body = f"New SkinFix appointment booked.\n\n{_appointment_summary(appt)}\nPhone: {phone}\nEmail: {appt['email']}"
    _safe_google(send_email, appt['email'], 'SkinFix appointment confirmation', patient_body)
    _safe_google(send_email, current_app.config['DOCTOR_EMAIL'], 'New SkinFix appointment', doctor_body)

    reset_session(phone)
    _back_button(phone, f"Your appointment is confirmed.\n\n{_appointment_summary(appt)}")


def _handle_manage(phone, upper):
    appt = latest_active_appointment(phone)
    if upper == 'MANAGE_VIEW':
        if not appt:
            _back_button(phone, 'No active appointment was found for this WhatsApp number.')
        else:
            _back_button(phone, _appointment_summary(appt))
        reset_session(phone)
        return
    if upper == 'MANAGE_CANCEL':
        if not appt:
            reset_session(phone)
            _back_button(phone, 'No active appointment was found to cancel.')
            return
        appt = update_appointment(appt['appointment_id'], status='Cancelled')
        _safe_google(delete_calendar_event, appt.get('calendar_event_id'))
        _safe_google(update_appointment_in_sheet, appt)
        _safe_google(send_email, appt['email'], 'SkinFix appointment cancelled', f"Your appointment {appt['appointment_id']} has been cancelled.")
        _safe_google(send_email, current_app.config['DOCTOR_EMAIL'], 'SkinFix appointment cancelled', _appointment_summary(appt))
        reset_session(phone)
        _back_button(phone, f"Appointment {appt['appointment_id']} has been cancelled.")
        return
    if upper == 'MANAGE_RESCHEDULE':
        if not appt:
            reset_session(phone)
            _back_button(phone, 'No active appointment was found to reschedule.')
            return
        update_session(phone, active_appointment_id=appt['appointment_id'], current_step='manage_reschedule_date')
        send_text(phone, 'Please enter the new preferred date (DD/MM/YYYY).')
        return
    send_buttons(phone, 'Please choose an option:', [('MANAGE_VIEW', 'View'), ('MANAGE_RESCHEDULE', 'Reschedule'), ('MANAGE_CANCEL', 'Cancel')])


def _finish_reschedule(phone, new_time):
    s = get_session(phone)
    ok, err = _validate_time(s['preferred_date'], new_time)
    if not ok:
        send_text(phone, err)
        return
    appt = get_appointment(s['active_appointment_id'])
    if not appt:
        reset_session(phone)
        _back_button(phone, 'The appointment could not be found. Please start again.')
        return
    appt = update_appointment(
        appt['appointment_id'],
        preferred_date=s['preferred_date'],
        preferred_time=new_time,
        status='Rescheduled',
    )
    start_dt = _parse_datetime(appt['preferred_date'], appt['preferred_time'])
    _safe_google(update_calendar_event, appt.get('calendar_event_id'), appt, start_dt)
    _safe_google(update_appointment_in_sheet, appt)
    _safe_google(send_email, appt['email'], 'SkinFix appointment rescheduled', _appointment_summary(appt))
    _safe_google(send_email, current_app.config['DOCTOR_EMAIL'], 'SkinFix appointment rescheduled', _appointment_summary(appt))
    reset_session(phone)
    _back_button(phone, f"Your appointment has been rescheduled.\n\n{_appointment_summary(appt)}")
