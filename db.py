"""SQLite persistence for the SkinFix portfolio demo."""
import sqlite3
from pathlib import Path

from flask import current_app, g

SESSION_FIELDS = {
    "current_step", "patient_type", "patient_name", "email", "treatment",
    "preferred_date", "preferred_time", "active_appointment_id",
}
APPOINTMENT_FIELDS = {"status", "calendar_event_id", "preferred_date", "preferred_time"}


def connection():
    if "skinfix_db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        g.skinfix_db = conn
    return g.skinfix_db


def close_db(error=None):
    conn = g.pop("skinfix_db", None)
    if conn is not None:
        conn.close()


def init_db():
    connection().executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            phone TEXT PRIMARY KEY, current_step TEXT NOT NULL DEFAULT 'main_menu',
            patient_type TEXT, patient_name TEXT, email TEXT, treatment TEXT,
            preferred_date TEXT, preferred_time TEXT, active_appointment_id TEXT
        );
        CREATE TABLE IF NOT EXISTS appointments (
            appointment_id TEXT PRIMARY KEY, phone TEXT NOT NULL, patient_name TEXT NOT NULL,
            email TEXT NOT NULL, patient_type TEXT, treatment TEXT NOT NULL,
            preferred_date TEXT NOT NULL, preferred_time TEXT NOT NULL,
            status TEXT NOT NULL, calendar_event_id TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS appointments_by_phone ON appointments(phone);
        CREATE TABLE IF NOT EXISTS urgent_requests (
            id INTEGER PRIMARY KEY, phone TEXT NOT NULL, message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)


def get_session(phone):
    conn = connection()
    with conn:
        conn.execute("INSERT OR IGNORE INTO sessions(phone) VALUES (?)", (phone,))
        return dict(conn.execute("SELECT * FROM sessions WHERE phone=?", (phone,)).fetchone())


def reset_session(phone):
    with connection() as conn:
        conn.execute("DELETE FROM sessions WHERE phone=?", (phone,))


def update_session(phone, **changes):
    get_session(phone)
    _update("sessions", "phone", phone, changes, SESSION_FIELDS)


def _update(table, key, value, changes, allowed):
    if not changes or changes.keys() - allowed:
        raise ValueError("Unsupported update fields")
    assignments = ", ".join(f"{field}=?" for field in changes)
    with connection() as conn:
        conn.execute(f"UPDATE {table} SET {assignments} WHERE {key}=?", (*changes.values(), value))


def get_appointment(appointment_id):
    row = connection().execute(
        "SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,)
    ).fetchone()
    return dict(row) if row else None


def create_appointment(data):
    with connection() as conn:
        conn.execute("""
            INSERT INTO appointments(appointment_id, phone, patient_name, email, patient_type,
                                     treatment, preferred_date, preferred_time, status)
            VALUES (:appointment_id, :phone, :patient_name, :email, :patient_type,
                    :treatment, :preferred_date, :preferred_time, :status)
        """, data)
    return get_appointment(data["appointment_id"])


def update_appointment(appointment_id, **changes):
    _update("appointments", "appointment_id", appointment_id, changes, APPOINTMENT_FIELDS)
    return get_appointment(appointment_id)


def latest_active_appointment(phone):
    row = connection().execute("""
        SELECT * FROM appointments WHERE phone=? AND status IN ('Confirmed', 'Rescheduled')
        ORDER BY rowid DESC LIMIT 1
    """, (phone,)).fetchone()
    return dict(row) if row else None


def add_urgent_request(phone, message):
    with connection() as conn:
        conn.execute("INSERT INTO urgent_requests(phone, message) VALUES (?, ?)", (phone, message))
