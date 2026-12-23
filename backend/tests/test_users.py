import json
from datetime import datetime, timezone

import pytest

from cutline import api, auth, users

OWNER = "owner@example.com"


class FakeTable:
    def __init__(self):
        self.items = {}

    def get_item(self, Key, **_):
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": item} if item else {}

    def put_item(self, Item, **_):
        self.items[(Item["pk"], Item["sk"])] = Item

    def delete_item(self, Key, **_):
        old = self.items.pop((Key["pk"], Key["sk"]), None)
        return {"Attributes": old} if old else {}

    def query(self, KeyConditionExpression, **_):
        pk = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [v for (p, _s), v in self.items.items() if p == pk]}


class FakeCognito:
    def __init__(self):
        self.users = {}
        self.calls = []

    def add(self, email, sub, enabled=True, status="CONFIRMED", name=None, when=None):
        when = when or datetime(2026, 12, 1, tzinfo=timezone.utc)
        attrs = [{"Name": "email", "Value": email}, {"Name": "sub", "Value": sub}]
        if name:
            attrs.append({"Name": "name", "Value": name})
        self.users[sub] = {"Username": sub, "Enabled": enabled, "UserStatus": status,
                           "UserCreateDate": when, "UserLastModifiedDate": when, "Attributes": attrs}

    def admin_create_user(self, **kw):
        self.calls.append(("create", kw["Username"], kw.get("MessageAction"), kw["TemporaryPassword"]))
        if kw.get("MessageAction") == "RESEND":
            sub = next(u for u, v in self.users.items()
                       if any(a["Value"] == kw["Username"] for a in v["Attributes"]))
            self.users[sub]["UserLastModifiedDate"] = datetime.now(timezone.utc)
            return {}
        attrs = {a["Name"]: a["Value"] for a in kw["UserAttributes"]}
        self.add(kw["Username"], "sub-" + kw["Username"], status="FORCE_CHANGE_PASSWORD", name=attrs.get("name"),
                 when=datetime.now(timezone.utc))
        return {}

    def admin_update_user_attributes(self, Username, UserAttributes, **_):
        attrs = [a for a in self.users[Username]["Attributes"] if a["Name"] not in {x["Name"] for x in UserAttributes}]
        self.users[Username]["Attributes"] = attrs + UserAttributes

    def list_users(self, **_):
        return {"Users": list(self.users.values())}

    def admin_enable_user(self, Username, **_):
        self.users[Username]["Enabled"] = True

    def admin_disable_user(self, Username, **_):
        self.users[Username]["Enabled"] = False

    def admin_user_global_sign_out(self, Username, **_):
        self.calls.append(("signout", Username))

    def admin_delete_user(self, Username, **_):
        self.calls.append(("delete", Username))
        del self.users[Username]


class FakeS3:
    def get_paginator(self, _name):
        class P:
            def paginate(self, **_):
                return [{"Contents": []}]
        return P()


@pytest.fixture
def env(monkeypatch):
    table, cog = FakeTable(), FakeCognito()
    monkeypatch.setenv("OWNER_EMAIL", OWNER)
    monkeypatch.setenv("USER_POOL_ID", "pool")
    monkeypatch.delenv("ALLOWED_EMAILS", raising=False)
    monkeypatch.setattr(users.c, "table", lambda: table)
    monkeypatch.setattr(users.c, "s3", lambda: FakeS3())
    monkeypatch.setattr(users, "_cognito", lambda: cog)
    return table, cog


def call(method, path, email, body=None, act_as=None, verified="true"):
    event = {"requestContext": {"http": {"method": method},
                                "authorizer": {"jwt": {"claims": {"sub": "s-" + email, "email": email,
                                                                  "email_verified": verified}}}},
             "rawPath": "/api" + path, "body": json.dumps(body) if body is not None else None,
             "headers": {"x-cutline-as": act_as} if act_as else {}}
    res = api.handler(event, None)
    return res["statusCode"], json.loads(res["body"])


def signup(email):
    return auth.handler({"request": {"userAttributes": {"email": email}}}, None)


def test_only_owner_and_invited_can_sign_up(env):
    assert signup(OWNER.upper())
    with pytest.raises(Exception):
        signup("stranger@example.com")
    assert call("POST", "/users", OWNER, {"email": "Friend@Example.com", "name": "Friend"})[0] == 200
    assert signup("friend@example.com")


def test_regular_user_cannot_manage_users(env):
    assert call("GET", "/me", "friend@example.com")[1]["role"] == "user"
    assert call("GET", "/me", OWNER)[1]["role"] == "owner"
    for method, path, body in [("GET", "/users", None), ("POST", "/users", {"email": "x@y.com", "name": "X"}),
                               ("PATCH", "/users/a%40b.com", {"enabled": False}), ("DELETE", "/users/a%40b.com", None),
                               ("POST", "/users/a%40b.com/invite", None)]:
        assert call(method, path, "friend@example.com", body)[0] == 403


def test_owner_full_crud(env):
    _table, cog = env
    status, row = call("POST", "/users", OWNER, {"email": "friend@example.com", "name": " Sam   Lee "})
    assert status == 200 and row["name"] == "Sam Lee" and row["status"] == "invited" and row["emailed"]
    create = [c for c in cog.calls if c[0] == "create"][0]
    assert create[1] == "friend@example.com" and create[2] is None and create[3].isalnum()
    assert call("POST", "/users", OWNER, {"email": "friend@example.com", "name": "Sam"})[0] == 400
    assert call("POST", "/users", OWNER, {"email": "not-an-email", "name": "Sam"})[0] == 400
    assert call("POST", "/users", OWNER, {"email": "new@example.com"})[0] == 400  # a name is needed
    # They open the link and choose a password.
    cog.users["sub-friend@example.com"]["UserStatus"] = "CONFIRMED"
    rows = call("GET", "/users", OWNER)[1]["users"]
    assert [(r["email"], r["role"], r["status"]) for r in rows] == [
        (OWNER, "owner", "invited"), ("friend@example.com", "user", "active")]
    assert call("PATCH", "/users/friend%40example.com", OWNER, {"name": "Samuel Lee"})[1]["name"] == "Samuel Lee"
    assert call("PATCH", "/users/friend%40example.com", OWNER, {"name": "  "})[0] == 400
    assert call("PATCH", "/users/friend%40example.com", OWNER, {})[0] == 400
    status, row = call("PATCH", "/users/friend%40example.com", OWNER, {"enabled": False})
    assert status == 200 and row["status"] == "disabled" and ("signout", "sub-friend@example.com") in cog.calls
    blocked = {"pk": "USER#sub-friend@example.com", "sk": "NOPAIR"}
    assert env[0].get_item(Key=blocked).get("Item")
    assert call("PATCH", "/users/friend%40example.com", OWNER, {"enabled": True})[1]["status"] == "active"
    assert not env[0].get_item(Key=blocked).get("Item")
    assert call("POST", "/users/friend%40example.com/invite", OWNER)[0] == 400  # already has an account
    assert call("DELETE", "/users/friend%40example.com", OWNER)[0] == 200
    assert "sub-friend@example.com" not in cog.users
    assert [r["email"] for r in call("GET", "/users", OWNER)[1]["users"]] == [OWNER]
    with pytest.raises(Exception):
        signup("friend@example.com")


def test_invites_expire_and_can_be_sent_again(env):
    table, cog = env
    cog.add("late@example.com", "sub-late", status="FORCE_CHANGE_PASSWORD", name="Late",
            when=datetime(2026, 1, 1, tzinfo=timezone.utc))
    table.put_item(Item={"pk": "INVITE", "sk": "EMAIL#late@example.com", "email": "late@example.com"})
    row = next(r for r in call("GET", "/users", OWNER)[1]["users"] if r["email"] == "late@example.com")
    assert row["status"] == "expired" and row["name"] == "Late"
    status, row = call("POST", "/users/late%40example.com/invite", OWNER)
    assert status == 200 and row["status"] == "invited"
    assert ("create", "late@example.com", "RESEND") == cog.calls[-1][:3]


def test_older_invites_get_their_first_email(env):
    table, cog = env
    table.put_item(Item={"pk": "INVITE", "sk": "EMAIL#old@example.com", "email": "old@example.com", "name": "Old"})
    row = next(r for r in call("GET", "/users", OWNER)[1]["users"] if r["email"] == "old@example.com")
    assert row["emailed"] is False
    status, row = call("POST", "/users/old%40example.com/invite", OWNER)
    assert status == 200 and row["emailed"] and cog.calls[-1][:3] == ("create", "old@example.com", None)


def test_failed_invite_email_leaves_nothing_behind(env, monkeypatch):
    from botocore.exceptions import ClientError
    table, cog = env

    def boom(**_):
        raise ClientError({"Error": {"Code": "LimitExceededException", "Message": "x"}}, "AdminCreateUser")
    monkeypatch.setattr(cog, "admin_create_user", boom)
    status, body = call("POST", "/users", OWNER, {"email": "x@example.com", "name": "X"})
    assert status == 400 and "limit" in body["error"].lower()
    assert ("INVITE", "EMAIL#x@example.com") not in table.items


def test_owner_cannot_be_removed_or_disabled(env):
    assert call("DELETE", f"/users/{OWNER}", OWNER)[0] == 400
    assert call("PATCH", f"/users/{OWNER}", OWNER, {"enabled": False})[0] == 400
    assert call("DELETE", "/users/ghost%40example.com", OWNER)[0] == 404


def test_owner_works_on_someone_elses_videos(env, monkeypatch):
    _table, cog = env
    cog.add("jamie@example.com", "sub-jamie")
    seen = []
    monkeypatch.setattr(api.store, "list_for", lambda uid: seen.append(uid) or [])
    assert call("GET", "/projects", OWNER, act_as="jamie@example.com")[0] == 200
    assert call("GET", "/projects", OWNER)[0] == 200
    assert seen == ["sub-jamie", "s-" + OWNER]


def test_acting_as_is_owner_only_and_limited(env, monkeypatch):
    _table, cog = env
    cog.add("jamie@example.com", "sub-jamie")
    cog.add("sam@example.com", "sub-sam")
    monkeypatch.setattr(api.store, "list_for", lambda uid: [])
    status, body = call("GET", "/projects", "sam@example.com", act_as="jamie@example.com")
    assert status == 403 and "owner" in body["error"]
    status, body = call("POST", "/projects/abcdef123456/publish", OWNER, {"platforms": []}, act_as="jamie@example.com")
    assert status == 403 and "own account" in body["error"]
    assert call("GET", "/connections", OWNER, act_as="jamie@example.com")[0] == 403
    assert call("GET", "/projects", OWNER, act_as="nobody@example.com")[0] == 404


def test_owner_needs_a_verified_email(env):
    # Someone who changed their email to another casing of the owner's has not verified it.
    assert call("GET", "/me", OWNER.upper(), verified="false")[1]["role"] == "user"
    assert call("GET", "/users", OWNER.upper(), verified="false")[0] == 403
    assert call("GET", "/projects", OWNER, act_as="x@example.com", verified="false")[0] == 403
    assert call("GET", "/me", OWNER)[1]["role"] == "owner"


def test_unfinished_old_sign_up_gets_a_fresh_invite(env):
    table, cog = env
    cog.add("half@example.com", "sub-half", status="UNCONFIRMED")
    table.put_item(Item={"pk": "INVITE", "sk": "EMAIL#half@example.com", "email": "half@example.com", "name": "Half"})
    status, row = call("POST", "/users/half%40example.com/invite", OWNER)
    assert status == 200 and row["status"] == "invited"
    assert ("delete", "sub-half") in cog.calls and cog.calls[-1][:3] == ("create", "half@example.com", None)
