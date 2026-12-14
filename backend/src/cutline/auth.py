"""Cognito pre sign-up trigger: the app is private.

- The very first account in the user pool is allowed (that is the owner).
- After that, only emails listed in ALLOWED_EMAILS (comma-separated, set from a GitHub secret,
  never committed) may sign up. Everyone else is refused.
"""
import os

import boto3


def _pool_has_users(pool_id: str) -> bool:
    res = boto3.client("cognito-idp").list_users(UserPoolId=pool_id, Limit=1)
    return bool(res.get("Users"))


def handler(event, _context):
    allowed = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
    email = (event.get("request", {}).get("userAttributes", {}).get("email") or "").lower()
    if email in allowed or not _pool_has_users(event["userPoolId"]):
        return event
    raise Exception("This app is private. Ask the owner to add your email.")
