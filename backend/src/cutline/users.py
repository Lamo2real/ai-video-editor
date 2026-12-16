"""Who may use Cutline, and the owner's user management.

- The owner is the account whose email equals OWNER_EMAIL (set from a GitHub secret, never committed).
- Everyone else needs an invite: the owner adds their email, then they sign up with it.
- Invites live in DynamoDB (pk "INVITE", sk "EMAIL#<email>"); accounts live in Cognito.
"""
from __future__ import annotations

import os
import re

import boto3
from boto3.dynamodb.conditions import Key

from . import common as c

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")


def owner_email() -> str:
    return os.environ.get("OWNER_EMAIL", "").strip().lower()


def legacy_allowed() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}


def normalize_email(raw) -> str:
    email = str(raw or "").strip().lower()
    if not EMAIL.match(email):
        raise ValueError("That is not a valid email address.")
    return email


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
                out[email] = {"username": u["Username"], "sub": attrs.get("sub"), "enabled": u.get("Enabled", True),
                              "confirmed": u.get("UserStatus") == "CONFIRMED",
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
        else:
            status = "active" if account["confirmed"] else "invited"
    since = (account or {}).get("createdAt") or (invite or {}).get("createdAt")
    return {"email": email, "role": role, "status": status, "since": since}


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


def invite(email: str) -> dict:
    email = normalize_email(email)
    if is_owner(email):
        raise ValueError("That is your own account.")
    existing = get_user(email)
    if existing:
        raise ValueError("That person is already on the list.")
    c.table().put_item(Item={**_invite_key(email), "email": email, "createdAt": c.now_iso()})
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
    else:
        _cognito().admin_disable_user(UserPoolId=_pool(), Username=account["username"])
        _cognito().admin_user_global_sign_out(UserPoolId=_pool(), Username=account["username"])
    return get_user(email)


def _delete_data(sub: str) -> None:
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
