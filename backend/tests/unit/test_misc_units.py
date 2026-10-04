import io

import pytest
from pydantic import ValidationError

from app.llm.pricing import cost_usd
from app.llm.provider import DocumentPart, TextPart, Usage
from app.schemas.answers import AnswerIn
from app.schemas.search_profile import SearchProfileIn
from app.security.ratelimit import SlidingWindowLimiter
from app.services.profile.files import DOCX, PDF, TXT, UnsupportedFile, sniff_type, to_parts
from app.services.profile.skills import normalize_skill, normalize_skills
from app.storage.base import StorageError, user_key, validate_key


# --- rate limiter ---
def test_sliding_window() -> None:
    now = [0.0]
    lim = SlidingWindowLimiter(clock=lambda: now[0])
    assert all(lim.hit("k", 3)[0] for _ in range(3))
    ok, retry = lim.hit("k", 3)
    assert not ok and 59 < retry <= 60
    now[0] = 60.5
    assert lim.hit("k", 3)[0]
    assert lim.hit("other", 3)[0]


# --- pricing ---
def test_cost_usd_includes_cache_tokens() -> None:
    u = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=1_000_000, cache_write_tokens=0)
    # opus 5.5: $4 in + $2 out (0.1M * $20) + $0.20 cache read
    assert cost_usd("claude-opus-5-5", u) == pytest.approx(6.20)


def test_unknown_model_priced_fail_safe() -> None:
    u = Usage(output_tokens=1_000_000)
    assert cost_usd("mystery-model", u) >= cost_usd("claude-opus-5-5", u)


# --- search profile validation ---
def test_search_profile_defaults_are_conservative() -> None:
    sp = SearchProfileIn(name="AI Engineer - Bengaluru")
    assert sp.mode.value == "review"
    assert sp.max_post_age_hours == 24
    assert sp.max_applicants == 10
    assert sp.unknown_applicants_policy.value == "allow"


def test_auto_mode_requires_confirmation() -> None:
    with pytest.raises(ValidationError, match="confirm_auto"):
        SearchProfileIn(name="x", mode="auto")
    assert SearchProfileIn(name="x", mode="auto", confirm_auto=True).mode.value == "auto"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"exp_min": 5, "exp_max": 2},
        {"salary_min": 10, "salary_max": 1},
        {"platforms": ["monster"]},
        {"scoring_weights": {"skills": 0, "title": 0, "experience": 0, "location": 0, "salary": 0}},
        {"scoring_weights": {"vibes": 10}},
        {"company_blacklist": ["Acme"], "company_whitelist": ["acme"]},
        {"max_applicants": 0},
    ],
)
def test_search_profile_rejects_invalid(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        SearchProfileIn(name="x", **kwargs)


def test_search_profile_cleans_lists() -> None:
    sp = SearchProfileIn(name="x", titles=["  AI  Engineer ", "ai engineer", "", "ML Engineer"])
    assert sp.titles == ["AI Engineer", "ML Engineer"]


# --- answers ---
@pytest.mark.parametrize(
    ("answer_type", "answer", "ok"),
    [("number", "30", True), ("number", "thirty", False), ("boolean", "Yes", True), ("boolean", "maybe", False),
     ("url", "https://github.com/me", True), ("url", "github.com/me", False)],
)
def test_answer_type_validation(answer_type: str, answer: str, ok: bool) -> None:
    kwargs = {"key": "k", "label": "L", "answer": answer, "answer_type": answer_type}
    if ok:
        AnswerIn(**kwargs)
    else:
        with pytest.raises(ValidationError):
            AnswerIn(**kwargs)


# --- skills ---
def test_skill_normalization() -> None:
    assert normalize_skill("ReactJS") == "react"
    assert normalize_skill("  K8s ") == "kubernetes"
    assert normalize_skill("Rust") == "rust"
    assert normalize_skills(["JS", "javascript", "TS"]) == ["javascript", "typescript"]
    assert normalize_skill("foo", {"foo": "bar"}) == "bar"


# --- uploads ---
def _docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_paragraph("Jane Doe - Senior Engineer")
    d.add_paragraph("Built distributed systems in Python and Go for 6 years at Acme Corp.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_sniff_types() -> None:
    assert sniff_type("cv.pdf", b"%PDF-1.7 ...") == PDF
    assert sniff_type("cv.docx", _docx_bytes()) == DOCX
    assert sniff_type("cv.txt", b"hello") == TXT
    with pytest.raises(UnsupportedFile):
        sniff_type("cv.pdf", b"MZ\x90\x00 not a pdf")
    with pytest.raises(UnsupportedFile):
        sniff_type("cv.exe", b"\x00\x01")


def test_to_parts() -> None:
    assert isinstance(to_parts(PDF, b"%PDF-1.7")[0], DocumentPart)
    part = to_parts(DOCX, _docx_bytes())[0]
    assert isinstance(part, TextPart) and "Acme Corp" in part.text
    with pytest.raises(UnsupportedFile):
        to_parts(TXT, b"too short")


# --- storage keys ---
def test_storage_keys() -> None:
    assert user_key("u1", "resumes", "a.pdf") == "users/u1/resumes/a.pdf"
    for bad in ["../etc/passwd", "users/../x", "/abs", "a//b", "a b"]:
        with pytest.raises(StorageError):
            validate_key(bad)
