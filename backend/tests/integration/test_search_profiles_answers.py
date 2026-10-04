import httpx

SP = {
    "name": "AI Engineer - Bengaluru",
    "titles": ["AI Engineer", "ML Engineer"],
    "must_have_skills": ["Python", "LLMs"],
    "locations": ["Bengaluru"],
    "work_modes": ["hybrid", "remote"],
    "platforms": ["naukri", "linkedin"],
}


async def test_search_profile_crud(user_client: httpx.AsyncClient) -> None:
    r = await user_client.post("/api/search-profiles", json=SP)
    assert r.status_code == 201, r.text
    sp = r.json()
    assert sp["mode"] == "review" and sp["max_applicants"] == 10 and sp["max_post_age_hours"] == 24

    assert (await user_client.post("/api/search-profiles", json=SP)).status_code == 409

    updated = {**SP, "name": "AI Engineer - Remote", "max_applicants": 5}
    r = await user_client.put(f"/api/search-profiles/{sp['id']}", json=updated)
    assert r.status_code == 200 and r.json()["max_applicants"] == 5

    listed = (await user_client.get("/api/search-profiles")).json()
    assert [p["name"] for p in listed] == ["AI Engineer - Remote"]

    assert (await user_client.delete(f"/api/search-profiles/{sp['id']}")).status_code == 204
    assert (await user_client.get(f"/api/search-profiles/{sp['id']}")).status_code == 404


async def test_auto_mode_needs_tos_ack_and_confirmation(user_client: httpx.AsyncClient) -> None:
    auto = {**SP, "mode": "auto", "confirm_auto": True}
    assert (await user_client.post("/api/search-profiles", json=auto)).status_code == 403
    await user_client.post("/api/me/tos-ack", json={"accept": True})
    assert (await user_client.post("/api/search-profiles", json={**auto, "confirm_auto": False})).status_code == 422
    assert (await user_client.post("/api/search-profiles", json=auto)).status_code == 201


async def test_search_profiles_isolated(user_client: httpx.AsyncClient, make_client) -> None:
    sp = (await user_client.post("/api/search-profiles", json=SP)).json()
    other = await make_client()
    assert (await other.get(f"/api/search-profiles/{sp['id']}")).status_code == 404
    assert (await other.put(f"/api/search-profiles/{sp['id']}", json=SP)).status_code == 404
    assert (await other.delete(f"/api/search-profiles/{sp['id']}")).status_code == 404
    assert (await other.get("/api/search-profiles")).json() == []


async def test_answer_bank_crud(user_client: httpx.AsyncClient, make_client) -> None:
    templates = (await user_client.get("/api/answers/templates")).json()
    assert any(t["key"] == "notice_period_days" for t in templates)

    body = {"key": "notice_period_days", "label": "Notice period (days)", "answer": "30", "answer_type": "number",
            "question_patterns": ["notice period"]}
    r = await user_client.post("/api/answers", json=body)
    assert r.status_code == 201, r.text
    ans = r.json()
    assert (await user_client.post("/api/answers", json=body)).status_code == 409
    bad = await user_client.put(f"/api/answers/{ans['id']}", json={**body, "answer": "a month"})
    assert bad.status_code == 422
    ok = await user_client.put(f"/api/answers/{ans['id']}", json={**body, "answer": "60"})
    assert ok.json()["answer"] == "60"

    other = await make_client()
    assert (await other.delete(f"/api/answers/{ans['id']}")).status_code == 404
    assert (await user_client.delete(f"/api/answers/{ans['id']}")).status_code == 204


async def test_sensitive_answer_values_not_logged(user_client: httpx.AsyncClient) -> None:
    body = {"key": "expected_ctc", "label": "Expected CTC", "answer": "4200000", "answer_type": "number",
            "is_sensitive": True}
    await user_client.post("/api/answers", json=body)
    events = (await user_client.get("/api/events", params={"type_prefix": "answers."})).json()
    assert events and all("4200000" not in str(e) for e in events)


async def test_answer_suggestions_come_from_the_current_profile(user_client: httpx.AsyncClient) -> None:
    assert (await user_client.get("/api/answers/suggestions")).json() == []  # no profile yet

    profile = {"contact": {"location": "Pune", "links": [{"label": "GitHub", "url": "https://github.com/jane"}]},
               "experience": [{"title": "Data Analyst", "company": "Globex", "current": True}],
               "total_years_experience": 3}
    assert (await user_client.put("/api/profile", json=profile)).status_code == 200
    got = {s["key"]: s["answer"] for s in (await user_client.get("/api/answers/suggestions")).json()}
    assert got == {"total_experience_years": "3", "current_location": "Pune", "current_company": "Globex",
                   "current_job_title": "Data Analyst", "github_url": "https://github.com/jane"}

    # Suggestions are never saved on their own.
    assert (await user_client.get("/api/answers")).json() == []
    keys = {t["key"] for t in (await user_client.get("/api/answers/templates")).json()}
    assert set(got) <= keys
