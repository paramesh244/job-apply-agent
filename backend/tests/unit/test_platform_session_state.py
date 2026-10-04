import pytest

from app.services.platforms import PLATFORMS, platform_settings
from app.services.platforms.session_state import SessionStateError, normalize_storage_state

NOW = 1_800_000_000.0
LINKEDIN = PLATFORMS["linkedin"]
NAUKRI = PLATFORMS["naukri"]


def test_cookie_editor_export_is_converted_and_filtered() -> None:
    raw = [
        {"name": "li_at", "value": "abc", "domain": ".linkedin.com", "path": "/",
         "expirationDate": NOW + 3600, "httpOnly": True, "secure": True, "sameSite": "no_restriction"},
        {"name": "lang", "value": "en", "domain": "www.linkedin.com", "session": True,
         "sameSite": "unspecified"},
        {"name": "SID", "value": "google", "domain": ".google.com", "expirationDate": NOW + 3600},
        {"name": "evil", "value": "x", "domain": "notlinkedin.com"},
    ]
    state = normalize_storage_state(raw, LINKEDIN, now=NOW)
    assert [c["name"] for c in state["cookies"]] == ["li_at", "lang"]
    li_at, lang = state["cookies"]
    assert li_at["sameSite"] == "None" and li_at["secure"] and li_at["expires"] == NOW + 3600
    assert lang["expires"] == -1 and lang["sameSite"] == "Lax" and lang["path"] == "/"
    assert state["origins"] == []


def test_storage_state_keeps_only_platform_origins() -> None:
    raw = {
        "cookies": [{"name": "nauk_sid", "value": "1", "domain": ".naukri.com", "expires": -1}],
        "origins": [
            {"origin": "https://www.naukri.com", "localStorage": [{"name": "k", "value": "v"}]},
            {"origin": "https://accounts.google.com", "localStorage": [{"name": "k", "value": "v"}]},
        ],
    }
    state = normalize_storage_state(raw, NAUKRI, now=NOW)
    assert [o["origin"] for o in state["origins"]] == ["https://www.naukri.com"]


def test_same_site_none_without_secure_is_downgraded() -> None:
    raw = [{"name": "a", "value": "1", "domain": "naukri.com", "sameSite": "None", "secure": False}]
    assert normalize_storage_state(raw, NAUKRI, now=NOW)["cookies"][0]["sameSite"] == "Lax"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"foo": 1}, "Expected a cookie list"),
        ([{"name": "SID", "value": "1", "domain": ".google.com"}], "No linkedin.com cookies"),
        ([{"name": "li_at", "value": "1", "domain": ".linkedin.com", "expirationDate": NOW - 1}], "expired"),
        ([{"name": "lang", "value": "en", "domain": ".linkedin.com"}], "signed-in LinkedIn session"),
    ],
)
def test_rejects_unusable_sessions(raw: object, message: str) -> None:
    with pytest.raises(SessionStateError, match=message):
        normalize_storage_state(raw, LINKEDIN, now=NOW)


def test_platform_settings_fill_in_platforms_added_later() -> None:
    stored = {"linkedin": {"enabled": True, "max_hour": 3, "max_day": 8, "cooldown_s": [180, 480]}}
    merged = platform_settings(stored)
    assert set(merged) == set(PLATFORMS)
    assert merged["linkedin"]["enabled"] is True
    assert merged["wellfound"] == {"enabled": False, "max_hour": 2, "max_day": 8, "cooldown_s": [180, 480]}
