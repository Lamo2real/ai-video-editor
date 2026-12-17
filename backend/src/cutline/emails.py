"""Cognito custom message trigger: the emails Cutline sends, instead of Cognito's plain defaults.

Each email has one big button that does the whole job:
- Invite (owner added you): opens Cutline signed in as you, where you only choose a password.
- Forgot password: opens Cutline on "Choose a new password", with the code already filled in.
- Other codes (older sign-ups, email changes): the code, large and easy to copy.

Cognito swaps {####} for the code (for invites: the one-time password users.py makes, letters and digits
only, so it is safe inside a link) and {username} for the account name, which must appear in invites.
The site's address is read from SSM because the user pool cannot depend on CloudFront in Terraform.
"""
from __future__ import annotations

import html
import logging
import os
from functools import lru_cache
from urllib.parse import quote

import boto3

log = logging.getLogger(__name__)

INK, MUTED, ACCENT, PAGE, LINE = "#16181d", "#5b616e", "#2f62e0", "#eef0f4", "#e3e6ec"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


@lru_cache(maxsize=1)
def origin() -> str:
    name = os.environ.get("ORIGIN_PARAM")
    if not name:
        return os.environ.get("APP_ORIGIN", "").rstrip("/")
    try:
        return boto3.client("ssm").get_parameter(Name=name)["Parameter"]["Value"].rstrip("/")
    except Exception:  # noqa: BLE001
        log.exception("could not read the site address")
        return ""


def _first_name(attrs: dict) -> str:
    return (attrs.get("name") or "").split(" ")[0]


def page(title: str, intro: str, button: str | None, link: str | None, after: str, footer: str,
         hidden: str = "") -> str:
    """One email: logo, a short title, a sentence, one button, a fallback link and a quiet footer.
    Tables and inline styles, because that is what every mail app renders the same way."""
    base = origin()
    logo = (f'<img src="{base}/mark-192.png" width="40" height="40" alt="" '
            f'style="display:block;border:0;border-radius:10px">' if base else "")
    cta = ""
    if button and link:
        cta = f"""
<tr><td style="padding:8px 0 24px">
  <table role="presentation" cellspacing="0" cellpadding="0"><tr>
    <td bgcolor="{ACCENT}" style="border-radius:12px">
      <a href="{link}" style="display:inline-block;padding:16px 32px;font:600 17px {FONT};color:#ffffff;text-decoration:none;border-radius:12px">{button}</a>
    </td>
  </tr></table>
</td></tr>
<tr><td style="padding:0 0 8px;font:14px/1.5 {FONT};color:{MUTED}">
  Button not working? Copy this into your browser:<br>
  <a href="{link}" style="color:{ACCENT};word-break:break-all">{html.escape(link)}</a>
</td></tr>"""
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{title}</title></head>
<body style="margin:0;padding:0;background:{PAGE}">{hidden}
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="{PAGE}"><tr><td align="center" style="padding:32px 16px">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px">
    <tr><td style="padding:0 0 20px">
      <table role="presentation" cellspacing="0" cellpadding="0"><tr>
        <td style="padding-right:10px">{logo}</td>
        <td style="font:600 20px {FONT};color:{INK};letter-spacing:-0.01em">Cutline</td>
      </tr></table>
    </td></tr>
    <tr><td bgcolor="#ffffff" style="border-radius:20px;padding:32px 28px;border:1px solid {LINE}">
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
        <tr><td style="padding:0 0 12px;font:600 26px/1.25 {FONT};color:{INK};letter-spacing:-0.02em">{title}</td></tr>
        <tr><td style="padding:0 0 24px;font:17px/1.5 {FONT};color:{INK}">{intro}</td></tr>{cta}
        <tr><td style="padding:16px 0 0;font:15px/1.5 {FONT};color:{MUTED}">{after}</td></tr>
      </table>
    </td></tr>
    <tr><td style="padding:20px 8px 0;font:13px/1.5 {FONT};color:{MUTED}">{footer}</td></tr>
  </table>
</td></tr></table>
</body></html>"""


def invite(attrs: dict, code: str, username: str) -> tuple[str, str]:
    email = attrs.get("email", "")
    first = _first_name(attrs)
    link = f"{origin()}/#/welcome?email={quote(email)}&name={quote(first)}&code={code}" if origin() else None
    hi = f"Hi {html.escape(first)}," if first else "Hi,"
    body = page(
        title="You're invited to Cutline",
        intro=f"{hi}<br><br>Cutline turns the clips on your phone into short videos, ready to post. "
              "Your account is ready. Tap the button and choose a password, that's all.",
        button="Open Cutline",
        link=link,
        after=f"Next time, sign in with <strong>{html.escape(email)}</strong> and your password. "
              "This button works for 7 days.",
        footer="You got this email because the owner of Cutline added you. "
               "Not expecting it? You can ignore it and nothing happens.",
        # Cognito insists both placeholders appear in an invite; the account name stays out of sight.
        hidden=f"<!-- {username} -->",
    )
    if not link:  # No site address: the code must still be readable.
        body = body.replace("Tap the button and choose a password, that's all.",
                            f"Sign in with this email and the password <strong>{code}</strong>, then choose your own.")
    return "You're invited to Cutline", body


def reset(attrs: dict, code: str) -> tuple[str, str]:
    email = attrs.get("email", "")
    link = f"{origin()}/#/reset?email={quote(email)}&code={code}" if origin() else None
    first = _first_name(attrs)
    body = page(
        title="Choose a new password",
        intro=(f"Hi {html.escape(first)}, someone" if first else "Someone")
              + " asked to reset the password for your Cutline account. Tap the button to choose a new one.",
        button="Choose a new password",
        link=link,
        after=f"Or type this code in Cutline: <strong style=\"font-size:20px;letter-spacing:0.12em;color:{INK}\">{code}</strong>",
        footer="Didn't ask for this? Ignore this email. Your password stays the same.",
    )
    return "Choose a new Cutline password", body


def code_only(attrs: dict, code: str) -> tuple[str, str]:
    body = page(
        title="Your Cutline code",
        intro="Type this code in Cutline to continue.",
        button=None,
        link=None,
        after=f"<span style=\"font:600 32px {FONT};letter-spacing:0.2em;color:{INK}\">{code}</span>",
        footer="Didn't ask for a code? You can ignore this email.",
    )
    return "Your Cutline code", body


def handler(event, _context):
    source = event.get("triggerSource", "")
    req = event.get("request", {})
    attrs = req.get("userAttributes", {}) or {}
    code = req.get("codeParameter") or "{####}"
    if source == "CustomMessage_AdminCreateUser":
        subject, body = invite(attrs, code, req.get("usernameParameter") or "{username}")
    elif source == "CustomMessage_ForgotPassword":
        subject, body = reset(attrs, code)
    else:
        subject, body = code_only(attrs, code)
    event.setdefault("response", {})
    event["response"]["emailSubject"] = subject
    event["response"]["emailMessage"] = body
    return event
