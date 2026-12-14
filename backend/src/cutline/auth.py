"""Cognito pre sign-up trigger: only invited email addresses may create an account.

ALLOWED_EMAILS is a comma-separated list (set from a GitHub Actions variable, never committed).
An empty list blocks every sign-up, so a fresh deploy is closed by default.
"""
import os


def handler(event, _context):
    allowed = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
    email = (event.get("request", {}).get("userAttributes", {}).get("email") or "").lower()
    if email not in allowed:
        raise Exception("This app is invite only. Ask the owner to add your email.")
    return event
