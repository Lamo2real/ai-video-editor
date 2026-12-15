"""Cognito pre sign-up trigger: the app is invite-only.

Allowed: the owner (OWNER_EMAIL), anyone the owner has invited in the app, and the old
ALLOWED_EMAILS list. Everyone else is refused.
"""
from . import users


def handler(event, _context):
    email = (event.get("request", {}).get("userAttributes", {}).get("email") or "").lower()
    if users.may_sign_up(email):
        return event
    raise Exception("This app is invite-only. Ask the owner to add your email.")
