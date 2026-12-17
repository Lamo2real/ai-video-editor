from cutline import emails


def run(source, attrs, code="{####}", username="{username}"):
    emails.origin.cache_clear()
    event = {"triggerSource": source, "request": {"userAttributes": attrs, "codeParameter": code,
                                                  "usernameParameter": username}, "response": {}}
    return emails.handler(event, None)["response"]


def test_invite_has_one_button_that_signs_in(monkeypatch):
    monkeypatch.delenv("ORIGIN_PARAM", raising=False)
    monkeypatch.setenv("APP_ORIGIN", "https://app.example.net/")
    res = run("CustomMessage_AdminCreateUser", {"email": "sam+x@example.com", "name": "Sam Lee"})
    body = res["emailMessage"]
    assert res["emailSubject"] == "You're invited to Cutline"
    assert "https://app.example.net/#/welcome?email=sam%2Bx%40example.com&amp;name=Sam&amp;code={####}" in body or \
        'href="https://app.example.net/#/welcome?email=sam%2Bx%40example.com&name=Sam&code={####}"' in body
    assert "{username}" in body and "{####}" in body  # Cognito refuses an invite without both
    assert "Hi Sam," in body and "Open Cutline" in body
    assert len(body) < 20000  # Cognito's limit


def test_names_are_escaped(monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://app.example.net")
    monkeypatch.delenv("ORIGIN_PARAM", raising=False)
    body = run("CustomMessage_AdminCreateUser", {"email": "a@b.co", "name": "<script>"})["emailMessage"]
    assert "<script>" not in body


def test_reset_links_to_new_password_and_shows_the_code(monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://app.example.net")
    monkeypatch.delenv("ORIGIN_PARAM", raising=False)
    res = run("CustomMessage_ForgotPassword", {"email": "a@b.co"})
    assert "#/reset?email=a%40b.co&code={####}" in res["emailMessage"]
    assert res["emailMessage"].count("{####}") >= 2


def test_without_a_site_address_the_code_is_still_readable(monkeypatch):
    monkeypatch.delenv("APP_ORIGIN", raising=False)
    monkeypatch.delenv("ORIGIN_PARAM", raising=False)
    body = run("CustomMessage_AdminCreateUser", {"email": "a@b.co"})["emailMessage"]
    assert "{####}" in body and "{username}" in body and "href" not in body


def test_other_codes_get_the_plain_code_email(monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://app.example.net")
    monkeypatch.delenv("ORIGIN_PARAM", raising=False)
    res = run("CustomMessage_ResendCode", {"email": "a@b.co"})
    assert res["emailSubject"] == "Your Cutline code" and "{####}" in res["emailMessage"]
