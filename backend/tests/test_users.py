import json
from datetime import datetime, timezone

import pytest

from cutline import api, auth, users

OWNER = "owner@example.com"


class FakeTable:
    def __init__(self):
        self.items = {}

    def get_item(self, Key):
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": item} if item else {}

    def put_item(self, Item, **_):
        self.items[(Item["pk"], Item["sk"])] = Item

    def delete_item(self, Key):
        self.items.pop((Key["pk"], Key["sk"]), None)

    def query(self, KeyConditionExpression, **_):
        pk = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [v for (p, _s), v in self.items.items() if p == pk]}


class FakeCognito:
    def __init__(self):
        self.users = {}
        self.calls = []

    def add(self, email, sub, enabled=True, status="CONFIRMED"):
        self.users[sub] = {"Username": sub, "Enabled": enabled, "UserStatus": status,
                           "UserCreateDate": datetime(2026, 12, 1, tzinfo=timezone.utc),
                           "Attributes": [{"Name": "email", "Value": email}, {"Name": "sub", "Value": sub}]}

    def list_users(self, **_):
        return {"Users": list(self.users.values())}

    def admin_enable_user(self, Username, **_):
        self.users[Username]["Enabled"] = True

    def admin_disable_user(self, Username, **_):
        self.users[Username]["Enabled"] = False

    def admin_user_global_sign_out(self, Username, **_):
        self.calls.append(("signout", Username))

    def admin_delete_user(self, Username, **_):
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


def call(method, path, email, body=None, act_as=None):
    event = {"requestContext": {"http": {"method": method},
                                "authorizer": {"jwt": {"claims": {"sub": "s-" + email, "email": email}}}},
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
    assert call("POST", "/users", OWNER, {"email": "Friend@Example.com"})[0] == 200
    assert signup("friend@example.com")


def test_regular_user_cannot_manage_users(env):
    assert call("GET", "/me", "friend@example.com")[1]["role"] == "user"
    assert call("GET", "/me", OWNER)[1]["role"] == "owner"
    for method, path, body in [("GET", "/users", None), ("POST", "/users", {"email": "x@y.com"}),
                               ("PATCH", "/users/a%40b.com", {"enabled": False}), ("DELETE", "/users/a%40b.com", None)]:
        assert call(method, path, "friend@example.com", body)[0] == 403


def test_owner_full_crud(env):
    _table, cog = env
    call("POST", "/users", OWNER, {"email": "friend@example.com"})
    assert call("POST", "/users", OWNER, {"email": "friend@example.com"})[0] == 400
    assert call("POST", "/users", OWNER, {"email": "not-an-email"})[0] == 400
    cog.add("friend@example.com", "sub-1")
    rows = call("GET", "/users", OWNER)[1]["users"]
    assert [(r["email"], r["role"], r["status"]) for r in rows] == [
        (OWNER, "owner", "invited"), ("friend@example.com", "user", "active")]
    status, row = call("PATCH", "/users/friend%40example.com", OWNER, {"enabled": False})
    assert status == 200 and row["status"] == "disabled" and ("signout", "sub-1") in cog.calls
    assert call("PATCH", "/users/friend%40example.com", OWNER, {"enabled": True})[1]["status"] == "active"
    assert call("DELETE", "/users/friend%40example.com", OWNER)[0] == 200
    assert "sub-1" not in cog.users
    assert [r["email"] for r in call("GET", "/users", OWNER)[1]["users"]] == [OWNER]
    with pytest.raises(Exception):
        signup("friend@example.com")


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
