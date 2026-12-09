import logging
import os
from pathlib import Path

import requests
from dotenv import dotenv_values
from flask import current_app

log = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / '.env'


def _runtime_meta_config():
    """Read Meta settings from .env at send time.

    This avoids stale Flask config when the access token is changed while
    testing. Values from .env take precedence; Flask config/env vars are
    fallback only.
    """
    values = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}

    def pick(name, default=''):
        value = values.get(name)
        if value is None or str(value).strip() == '':
            value = current_app.config.get(name) or os.getenv(name, default)
        return str(value or default).strip()

    return {
        'token': pick('META_ACCESS_TOKEN'),
        'phone_id': pick('META_PHONE_NUMBER_ID'),
        'version': pick('META_GRAPH_VERSION', 'v25.0'),
    }


def _url(cfg):
    return f"https://graph.facebook.com/{cfg['version']}/{cfg['phone_id']}/messages"


def _headers(cfg):
    return {
        'Authorization': f"Bearer {cfg['token']}",
        'Content-Type': 'application/json',
    }


def send_payload(payload):
    cfg = _runtime_meta_config()
    if not cfg['token'] or not cfg['phone_id']:
        log.error(
            'Meta credentials missing. .env path=%s token_present=%s phone_id_present=%s',
            ENV_FILE,
            bool(cfg['token']),
            bool(cfg['phone_id']),
        )
        return {'demo_only': True, 'payload': payload}

    response = requests.post(_url(cfg), headers=_headers(cfg), json=payload, timeout=30)
    if not response.ok:
        log.error('Meta API error %s', response.status_code)
        response.raise_for_status()
    return response.json()


def send_text(to, text):
    return send_payload({
        'messaging_product': 'whatsapp',
        'to': str(to).replace('+', '').strip(),
        'type': 'text',
        'text': {'preview_url': False, 'body': text},
    })


def send_image(to, image_url, caption=''):
    if not image_url:
        return None
    image = {'link': image_url}
    if caption:
        image['caption'] = caption
    return send_payload({
        'messaging_product': 'whatsapp',
        'to': str(to).replace('+', '').strip(),
        'type': 'image',
        'image': image,
    })


def send_buttons(to, body_text, buttons):
    return send_payload({
        'messaging_product': 'whatsapp',
        'to': str(to).replace('+', '').strip(),
        'type': 'interactive',
        'interactive': {
            'type': 'button',
            'body': {'text': body_text},
            'action': {
                'buttons': [
                    {
                        'type': 'reply',
                        'reply': {'id': button_id, 'title': title[:20]},
                    }
                    for button_id, title in buttons
                ]
            },
        },
    })


def send_list(to, body_text, button_text, section_title, rows, header_text=None):
    interactive = {
        'type': 'list',
        'body': {'text': body_text},
        'action': {
            'button': button_text[:20],
            'sections': [{
                'title': section_title[:24],
                'rows': [
                    {
                        'id': row_id,
                        'title': title[:24],
                        **({'description': desc[:72]} if desc else {}),
                    }
                    for row_id, title, desc in rows
                ],
            }],
        },
    }
    if header_text:
        interactive['header'] = {'type': 'text', 'text': header_text[:60]}
    return send_payload({
        'messaging_product': 'whatsapp',
        'to': str(to).replace('+', '').strip(),
        'type': 'interactive',
        'interactive': interactive,
    })


def _message_text(message):
    msg_type = message.get('type')
    if msg_type == 'text':
        return (message.get('text') or {}).get('body')
    if msg_type == 'interactive':
        interactive = message.get('interactive') or {}
        if interactive.get('type') == 'button_reply':
            return (interactive.get('button_reply') or {}).get('id')
        if interactive.get('type') == 'list_reply':
            return (interactive.get('list_reply') or {}).get('id')
    if msg_type == 'button':
        return (message.get('button') or {}).get('payload') or (message.get('button') or {}).get('text')
    return None


def extract_incoming(payload):
    found = []
    seen = set()

    def walk(node):
        if isinstance(node, dict):
            sender = node.get('from')
            msg_type = node.get('type')
            if sender and msg_type in {'text', 'interactive', 'button'}:
                text = _message_text(node)
                if text:
                    message_id = node.get('id') or ''
                    key = (message_id, str(sender), str(text))
                    if key not in seen:
                        seen.add(key)
                        found.append({
                            'from': str(sender).replace('+', '').strip(),
                            'text': str(text).strip(),
                            'raw': node,
                        })
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    log.info('Parsed %d inbound messages', len(found))
    return found


def extract_statuses(payload):
    statuses = []
    for entry in payload.get('entry', []) or []:
        for change in entry.get('changes', []) or []:
            value = change.get('value', {}) or {}
            for item in value.get('statuses', []) or []:
                message_id = item.get('id')
                status = item.get('status')
                if message_id and status:
                    statuses.append({
                        'id': message_id,
                        'status': status,
                        'recipient_id': item.get('recipient_id'),
                        'raw': item,
                    })
    if statuses:
        log.info('Parsed %d status events', len(statuses))
    return statuses
