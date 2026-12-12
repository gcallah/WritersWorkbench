"""Shared editor credentials and email-based password recovery."""
import hashlib
import hmac
import os
from pathlib import Path
import smtplib
import ssl
import tempfile
import time
from email.message import EmailMessage
from urllib.parse import urlsplit

from filelock import FileLock
from flask import current_app, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

RESET_TTL = 3600
RESET_COOLDOWN = 60
SESSION_VERSION = 'editor_credential_version'


def _password_path():
    return Path(current_app.config['EDITOR_PASSWORD_FILE'])


def _credential():
    path = _password_path()
    try:
        return path.read_text(encoding='utf-8').strip(), True
    except FileNotFoundError:
        return current_app.config.get('EDITOR_PASSWORD') or '', False


def configured():
    return bool(_credential()[0])


def login_version(username, password):
    credential, hashed = _credential()
    if not credential:
        return None
    valid_username = hmac.compare_digest(
        username.encode(), current_app.config['EDITOR_USERNAME'].encode())
    valid_password = (check_password_hash(credential, password) if hashed else
                      hmac.compare_digest(password.encode(), credential.encode()))
    if valid_username and valid_password:
        return _credential_version(credential, hashed)
    return None


def check_login(username, password):
    return login_version(username, password) is not None


def _credential_version(credential, hashed):
    value = f"{current_app.config['EDITOR_USERNAME']}\0{hashed}\0{credential}"
    return hmac.new(current_app.secret_key.encode() if isinstance(
        current_app.secret_key, str) else current_app.secret_key,
        value.encode(), hashlib.sha256).hexdigest()


def credential_version():
    return _credential_version(*_credential())


def logged_in():
    version = session.get(SESSION_VERSION)
    return (session.get('user') == current_app.config['EDITOR_USERNAME']
            and isinstance(version, str)
            and hmac.compare_digest(version, credential_version()))


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key,
                                  salt='editor-password-reset')


def make_token():
    return _serializer().dumps(credential_version())


def valid_token(token):
    try:
        version = _serializer().loads(token, max_age=RESET_TTL)
    except (BadSignature, SignatureExpired):
        return False
    return (isinstance(version, str)
            and hmac.compare_digest(version, credential_version()))


def reset_password(token, password):
    path = _password_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock'):
        if not valid_token(token):
            return False
        password_hash = generate_password_hash(password)
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                             dir=path.parent, delete=False) as f:
                name = f.name
                f.write(password_hash)
            os.replace(name, path)
        finally:
            if name and os.path.exists(name):
                os.unlink(name)
    return True


def recovery_configured():
    config = current_app.config
    try:
        base = urlsplit(config.get('EDITOR_RESET_BASE_URL') or '')
    except ValueError:
        return False
    safe_url = (base.scheme == 'https' or
                (base.scheme == 'http' and base.hostname in
                 ('localhost', '127.0.0.1', '::1')))
    return bool(config.get('EDITOR_RESET_STABLE_SECRET') and safe_url
                and base.hostname and not base.username and not base.password
                and base.path in ('', '/')
                and not base.query and not base.fragment
                and all(config.get(key) for key in
                        ('EDITOR_RESET_EMAIL', 'EDITOR_SMTP_HOST',
                         'EDITOR_SMTP_USER', 'EDITOR_SMTP_PASSWORD',
                         'EDITOR_SMTP_SENDER')))


def send_reset_email(reset_url):
    config = current_app.config
    message = EmailMessage()
    message['Subject'] = "Reset your Writer's Workbench editor password"
    message['From'] = config['EDITOR_SMTP_SENDER']
    message['To'] = config['EDITOR_RESET_EMAIL']
    message.set_content(
        f'Reset your editor password using this link within one hour:\n\n'
        f'{reset_url}\n\nIf you did not request this, ignore this email.\n')
    with smtplib.SMTP(config['EDITOR_SMTP_HOST'], 587, timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(config['EDITOR_SMTP_USER'], config['EDITOR_SMTP_PASSWORD'])
        smtp.send_message(message)


def send_reset_if_due(reset_url):
    path = _password_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock'):
        # A local timestamp avoids sending repeated messages during a burst.
        last_sent = current_app.extensions.get('editor_reset_last_sent')
        now = time.monotonic()
        if last_sent is not None and now - last_sent < RESET_COOLDOWN:
            return False
        send_reset_email(reset_url)
        current_app.extensions['editor_reset_last_sent'] = now
        return True
