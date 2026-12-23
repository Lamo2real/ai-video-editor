"""Who may use Cutline, and the owner's user management.

- The owner is the account whose email equals OWNER_EMAIL (set from a GitHub secret, never committed).
- Everyone else is invited by the owner: Cognito creates the account and emails them a link that signs
  them in (see emails.py). Nobody can sign up on their own.
- Invites live in DynamoDB (pk "INVITE", sk "EMAIL#<email>", with the person's name); accounts live in
  Cognito. Older invites made before invite emails existed have no account until the owner sends one.
"""
from __future__ import annotations

import os
import re
import secrets
import string
from datetime import datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from . import common as c
from . import resolve_link

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
# The invite link works this long (Cognito's temporary password lifetime, set in auth.tf).
INVITE_DAYS = 7


def owner_email() -> str:
    return os.environ.get("OWNER_EMAIL", "").strip().lower()


def legacy_allowed() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}


def normalize_email(raw) -> str:
    email = str(raw or "").strip().lower()
    if not EMAIL.match(email):
        raise ValueError("That is not a valid email address.")
    return email


def normalize_name(raw) -> str:
    name = " ".join(str(raw or "").split())
    if not name:
        raise ValueError("Type their name.")
    if len(name) > 60:
        raise ValueError("Keep the name under 60 characters.")
    return name


def is_owner(email: str | None) -> bool:
    return bool(owner_email()) and (email or "").lower() == owner_email()


def _invite_key(email: str) -> dict:
    return {"pk": "INVITE", "sk": f"EMAIL#{email}"}


def is_invited(email: str) -> bool:
    return "Item" in c.table().get_item(Key=_invite_key(email))


def may_sign_up(email: str) -> bool:
    email = (email or "").lower()
    return is_owner(email) or email in legacy_allowed() or is_invited(email)


def _cognito():
    return boto3.client("cognito-idp")


def _pool() -> str:
    return os.environ["USER_POOL_ID"]


def _cognito_users() -> dict[str, dict]:
    out, kwargs = {}, {"UserPoolId": _pool()}
    while True:
        res = _cognito().list_users(**kwargs)
        for u in res.get("Users", []):
            attrs = {a["Name"]: a["Value"] for a in u.get("Attributes", [])}
            email = attrs.get("email", "").lower()
            if email:
                modified = u.get("UserLastModifiedDate") or u["UserCreateDate"]
                out[email] = {"username": u["Username"], "sub": attrs.get("sub"), "enabled": u.get("Enabled", True),
                              "confirmed": u.get("UserStatus") == "CONFIRMED",
                              "waiting": u.get("UserStatus") == "FORCE_CHANGE_PASSWORD",
                              "unconfirmed": u.get("UserStatus") == "UNCONFIRMED",
                              "name": attrs.get("name"), "modified": modified,
                              "createdAt": u["UserCreateDate"].isoformat().replace("+00:00", "Z")}
        if not res.get("PaginationToken"):
            return out
        kwargs["PaginationToken"] = res["PaginationToken"]


def _invites() -> dict[str, dict]:
    res = c.table().query(KeyConditionExpression=Key("pk").eq("INVITE"))
    return {i["sk"].split("#", 1)[1]: c.from_ddb(i) for i in res["Items"]}


def _row(email: str, account: dict | None, invite: dict | None) -> dict:
    if is_owner(email):
        role, status = "owner", "active" if account else "invited"
    else:
        role = "user"
        if not account:
            status = "invited"
        elif not account["enabled"]:
            status = "disabled"
        elif account["confirmed"]:
            status = "active"
        elif account["waiting"] and datetime.now(timezone.utc) - account["modified"] > timedelta(days=INVITE_DAYS):
            status = "expired"
        else:
            status = "invited"
    since = (account or {}).get("createdAt") or (invite or {}).get("createdAt")
    name = (account or {}).get("name") or (invite or {}).get("name") or None
    return {"email": email, "name": name, "role": role, "status": status, "since": since,
            # Older invites have no account yet: their first invite email has not gone out.
            "emailed": bool(account)}


def sub_for(email: str) -> str:
    """The account id of a person, so the owner can work on their videos."""
    email = normalize_email(email)
    res = _cognito().list_users(UserPoolId=_pool(), Filter=f'email = "{email}"', Limit=5)
    for u in res.get("Users", []):
        attrs = {a["Name"]: a["Value"] for a in u.get("Attributes", [])}
        if attrs.get("email", "").lower() == email and attrs.get("sub"):
            return attrs["sub"]
    raise LookupError("That person has not created their account yet, so there are no videos to open.")


def list_users() -> list[dict]:
    accounts, invites = _cognito_users(), _invites()
    emails = set(accounts) | set(invites) | ({owner_email()} if owner_email() else set())
    rows = [_row(e, accounts.get(e), invites.get(e)) for e in emails]
    return sorted(rows, key=lambda r: (r["role"] != "owner", r["email"]))


def get_user(email: str) -> dict | None:
    accounts = {e: a for e, a in _cognito_users().items() if e == email}
    invite = _invites().get(email)
    if not accounts and not invite and not is_owner(email):
        return None
    return _row(email, accounts.get(email), invite)


def _temp_password() -> str:
    """The one-time password inside the invite link. Letters and digits only, so it is safe in a URL."""
    chars = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(chars) for _ in range(20))
        if any(ch.isdigit() for ch in pw) and any(ch.islower() for ch in pw) and any(ch.isupper() for ch in pw):
            return pw


def _send_invite(email: str, name: str | None, resend: bool) -> None:
    attrs = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}]
    if name:
        attrs.append({"Name": "name", "Value": name})
    args = {"UserPoolId": _pool(), "Username": email, "TemporaryPassword": _temp_password(),
            "DesiredDeliveryMediums": ["EMAIL"]}
    if resend:
        args["MessageAction"] = "RESEND"
    else:
        args["UserAttributes"] = attrs
    try:
        _cognito().admin_create_user(**args)
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "")
        if code == "LimitExceededException":
            raise ValueError("Today's email limit is reached. Try again tomorrow.") from err
        if code == "UsernameExistsException":
            raise ValueError("That email already has an account.") from err
        if code == "InvalidParameterException":
            raise ValueError("That email address can't receive an invite. Check it for typos.") from err
        raise


def invite(email: str, name=None) -> dict:
    """Adds a person and emails them a link that signs them in."""
    email, name = normalize_email(email), normalize_name(name)
    if is_owner(email):
        raise ValueError("That is your own account.")
    if get_user(email):
        raise ValueError("That person is already on the list.")
    # The record comes first: Cognito's sign-up check (auth.py) looks for it.
    c.table().put_item(Item={**_invite_key(email), "email": email, "name": name, "createdAt": c.now_iso()})
    try:
        _send_invite(email, name, resend=False)
    except Exception:
        c.table().delete_item(Key=_invite_key(email))
        # The account can exist even when the email failed: remove it so the next try starts clean.
        try:
            _cognito().admin_delete_user(UserPoolId=_pool(), Username=email)
        except Exception:  # noqa: BLE001
            pass
        raise
    return get_user(email)


def resend(email: str) -> dict:
    """Sends the invite email again with a fresh link, for someone who has not signed in yet."""
    email = normalize_email(email)
    row = get_user(email)
    if not row or row["role"] == "owner":
        raise LookupError("That person is not on the list.")
    if row["status"] in ("active", "disabled"):
        raise ValueError("They already have their account, so there is no invite to send.")
    account = _cognito_users().get(email)
    if account and account["unconfirmed"]:
        # An unfinished sign-up from before invites: Cognito can't resend to it, so start that account over.
        _cognito().admin_delete_user(UserPoolId=_pool(), Username=account["username"])
        account = None
    _send_invite(email, row.get("name"), resend=bool(account))
    return get_user(email)


def rename(email: str, name) -> dict:
    email, name = normalize_email(email), normalize_name(name)
    account = _cognito_users().get(email)
    record = c.table().get_item(Key=_invite_key(email)).get("Item")
    if not account and not record and not is_owner(email):
        raise LookupError("That person is not on the list.")
    if account:
        _cognito().admin_update_user_attributes(UserPoolId=_pool(), Username=account["username"],
                                                UserAttributes=[{"Name": "name", "Value": name}])
    if record:
        c.table().put_item(Item={**record, "name": name})
    return get_user(email)


def set_enabled(email: str, enabled: bool) -> dict:
    email = normalize_email(email)
    if is_owner(email):
        raise ValueError("The owner account cannot be turned off.")
    account = _cognito_users().get(email)
    if not account:
        raise LookupError("That person has not signed up yet.")
    if enabled:
        _cognito().admin_enable_user(UserPoolId=_pool(), Username=account["username"])
        if account.get("sub"):
            resolve_link.unblock(account["sub"])
    else:
        _cognito().admin_disable_user(UserPoolId=_pool(), Username=account["username"])
        if account.get("sub"):
            resolve_link.block(account["sub"])  # their computer has its own token, so signing out is not enough
        _cognito().admin_user_global_sign_out(UserPoolId=_pool(), Username=account["username"])
    return get_user(email)


def _delete_data(sub: str) -> None:
    resolve_link.forget(sub)  # first, so their computer can't write anything back
    table, kwargs = c.table(), {"KeyConditionExpression": Key("pk").eq(f"USER#{sub}")}
    while True:
        res = table.query(**kwargs)
        for item in res["Items"]:
            table.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
        if "LastEvaluatedKey" not in res:
            break
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]
    paginator = c.s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=c.MEDIA_BUCKET, Prefix=f"users/{sub}/"):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            c.s3().delete_objects(Bucket=c.MEDIA_BUCKET, Delete={"Objects": objs})


def remove(email: str) -> None:
    email = normalize_email(email)
    if is_owner(email):
        raise ValueError("The owner account cannot be removed.")
    account = _cognito_users().get(email)
    found = is_invited(email) or account
    if not found:
        raise LookupError("That person is not on the list.")
    c.table().delete_item(Key=_invite_key(email))
    if account:
        _cognito().admin_user_global_sign_out(UserPoolId=_pool(), Username=account["username"])
        _cognito().admin_delete_user(UserPoolId=_pool(), Username=account["username"])
        if account.get("sub"):
            _delete_data(account["sub"])
            resolve_link.block(account["sub"])  # their sign-in still works for up to an hour
