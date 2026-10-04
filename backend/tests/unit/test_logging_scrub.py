import json
import logging

from app.logging import REDACTED, JsonFormatter, scrub


def test_scrubs_sensitive_keys_recursively() -> None:
    out = scrub(
        {
            "email": "a@b.com",
            "password": "hunter2",
            "nested": {"api_key": "abc", "storage_state": {"cookies": []}, "ok": 1},
            "items": [{"refresh_token": "t"}],
        }
    )
    assert out["email"] == "a@b.com"
    assert out["password"] == REDACTED
    assert out["nested"]["api_key"] == REDACTED
    assert out["nested"]["storage_state"] == REDACTED
    assert out["nested"]["ok"] == 1
    assert out["items"][0]["refresh_token"] == REDACTED


def test_scrubs_token_patterns_in_strings() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcDEF123_-x"
    s = scrub(f"key sk-ant-api03-ABCDEFGH12345 auth Bearer abc.def jwt {jwt} password=hunter2")
    assert "sk-ant" not in s
    assert "abc.def" not in s
    assert jwt not in s
    assert "hunter2" not in s


def test_json_formatter_redacts_extra_fields() -> None:
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "login for %s", ("a@b.com",), None)
    rec.password = "hunter2"
    rec.session_cookie = "abc"
    out = json.loads(JsonFormatter().format(rec))
    assert out["msg"] == "login for a@b.com"
    assert out["password"] == REDACTED
    assert out["session_cookie"] == REDACTED
