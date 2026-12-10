# WhatsApp Appointment Chatbot for SkinFix Clinic

This WhatsApp chatbot automates appointment booking and management for SkinFix, a fictional clinic. Built with Python, Flask, and SQLite, it allows patients to book an appointment, view their latest active booking, reschedule or cancel it, and request an urgent callback from the clinic.

With Google integrations enabled, the chatbot sends booking confirmations to both the patient and the doctor via Gmail, adds appointments to the clinic’s Google Calendar, and updates booking records in Google Sheets.

## Demo Video

[Watch the SkinFix WhatsApp appointment walkthrough](https://drive.google.com/file/d/1eKteterNfwXPnTEgsC-pxEF9C0AcadCF/view)

## Run on Windows

Use Python 3.12. Extract the project and open PowerShell in the folder containing this README.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py
~~~

Open http://127.0.0.1:5000/health to check the local server. The server creates an empty database on first launch. On macOS or Linux, create the environment with python3.12 and use .venv/bin/python for the remaining commands.

## Architecture

| Component | Responsibility |
| --- | --- |
| app.py | Flask routes, webhook verification, operator OAuth entry point |
| whatsapp.py | Parse inbound events and send outgoing replies through Meta |
| handlers.py | Conversation steps and appointment workflows |
| db.py | SQLite schema, session state, appointments and urgent requests |
| google_services.py | OAuth credentials, Sheets rows, Calendar events and Gmail notifications |
| tests/test_portfolio.py | Flask client tests using a temporary database and simulated outbound messaging |

The database implementation was reconstructed from the calls in the supplied application. It initializes a fresh database. The portfolio version uses a text welcome in place of the original portrait.

## Verification

Run the test command above without credentials. The tests exercise booking, viewing, rescheduling and cancellation through signed webhook requests, persistence of an urgent request, the health endpoint, and rejection of requests missing required authentication. Each test uses fictional records. The GitHub Actions workflow runs the same suite on pushes and pull requests.

## Optional integration setup

1. Copy .env.example to .env locally. For WhatsApp, set the Meta phone number ID, access token, app secret and a private verification token. Configure the provider callback to the HTTPS URL of /webhook and subscribe to messages and delivery updates.
2. For Google, enable Sheets, Calendar and Gmail in a test project. Configure a web OAuth client with the exact HTTPS callback URL ending in /google/callback. Set the client credentials, sheet ID and tab, calendar ID and a test notification address.
3. Set an independent random Flask secret and operator password, using environment variables or the private .env file. Enable HTTPS before accessing /google/connect. Sign in as admin with the operator password, then authorize the intended test account. Limit network access to the operator routes and access to the local token directory.
4. Use only fictional records and dedicated test accounts. Verify actual delivery in WhatsApp, Gmail, Sheets and Calendar before describing any integration as live-tested.

## Known limitations

The offline suite does not validate provider authorization, delivery or API version compatibility. Bookings record a preferred time without checking overlapping appointments. Pending welcome-menu delivery state lives in memory. Separate webhook retries can repeat work, and a failed integration can leave external records out of sync. An urgent request records a callback request locally. This prototype is intended for a synthetic portfolio demonstration.

The local database, OAuth tokens, private environment file and logs must stay outside the public repository. Review video frames for personal details before adding a walkthrough link.
