import hashlib
import hmac
import logging
import os
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, request

from config import Config
from db import close_db, init_db
from google_services import authorization_url, google_configured, get_credentials, save_callback_credentials
from handlers import handle_delivery_status, handle_message
from whatsapp import extract_incoming, extract_statuses


def create_app(test_config=None):
    app = Flask(__name__, static_folder='static')
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    @app.get('/')
    def home():
        return '<h1>SkinFix appointment demo</h1><p><a href="/health">Service health</a></p>'

    @app.get('/health')
    def health():
        return jsonify({'ok': True, 'service': 'skinfix-whatsapp-automation'})

    @app.get('/privacy')
    def privacy():
        return '''<!doctype html><html><head><meta charset="utf-8"><title>SkinFix Privacy Policy</title></head>
        <body style="font-family:Arial;max-width:800px;margin:50px auto;padding:0 20px;line-height:1.6">
        <h1>SkinFix Demo Privacy Policy</h1>
        <p>This demo processes information submitted through WhatsApp for appointment booking, management and clinic communication.</p>
        <p>Data may include WhatsApp number, name, email, treatment selection, preferred appointment date/time and messages voluntarily submitted by the user.</p>
        <p>The demo uses Meta WhatsApp Cloud API and, when connected, Google Sheets, Google Calendar and Gmail for appointment administration.</p>
        </body></html>'''

    @app.get('/webhook')
    def verify_webhook():
        mode = request.args.get('hub.mode')
        token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')
        if mode == 'subscribe' and token and hmac.compare_digest(token.encode(), app.config['META_VERIFY_TOKEN'].encode()):
            return challenge or '', 200
        return 'Verification failed', 403

    def valid_signature(raw_body):
        secret = app.config.get('META_APP_SECRET')
        if not secret:
            return False
        received = request.headers.get('X-Hub-Signature-256', '')
        expected = 'sha256=' + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(received, expected)

    @app.post('/webhook')
    def webhook():
        raw = request.get_data()
        if not valid_signature(raw):
            abort(401)
        payload = request.get_json(silent=True) or {}
        for msg in extract_incoming(payload):
            try:
                handle_message(msg['from'], msg['text'])
            except Exception:
                app.logger.error('Failed to handle WhatsApp message')

        # Delivery-status events drive the opening sequence so WhatsApp renders
        # the doctor image first, then the welcome, then the interactive menu.
        for event in extract_statuses(payload):
            try:
                handle_delivery_status(event['id'], event['status'], event.get('recipient_id'))
            except Exception:
                app.logger.error('Failed to handle WhatsApp delivery status')

        return jsonify({'status': 'ok'}), 200

    @app.get('/google/connect')
    def google_connect():
        expected = os.environ.get('SKINFIX_ADMIN_PASSWORD')
        auth = request.authorization
        if not expected or not app.secret_key:
            abort(503)
        if not auth or auth.type.lower() != 'basic' or auth.username != 'admin' or not hmac.compare_digest(
            (auth.password or '').encode(), expected.encode()
        ):
            return 'Operator login required', 401, {'WWW-Authenticate': 'Basic realm="SkinFix"'}
        if not google_configured():
            abort(503)
        return redirect(authorization_url())

    @app.get('/google/callback')
    def google_callback():
        from flask import session
        if not session.get('google_oauth_state') or not session.get('google_code_verifier'):
            abort(403)
        save_callback_credentials(request.url)
        return 'Google account connected.'

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=5000, debug=False)
