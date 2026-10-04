import uuid

import httpx

from tests.conftest import register


async def test_register_sets_cookies_and_me_works(client: httpx.AsyncClient) -> None:
    user = await register(client)
    assert "jp_access" in client.cookies
    r = await client.get("/api/me")
    assert r.status_code == 200
    assert r.json()["email"] == user["email"]
    assert r.json()["tos_ack_at"] is None


async def test_duplicate_email_conflict(client: httpx.AsyncClient) -> None:
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
    await register(client, email)
    r = await client.post("/api/auth/register", json={"email": email.upper(), "password": "another-pass-9"})
    assert r.status_code == 409


async def test_weak_password_rejected(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/auth/register", json={"email": "weak@example.com", "password": "aaaaaaaaaa"})
    assert r.status_code == 422


async def test_login_and_bad_password(client: httpx.AsyncClient) -> None:
    email = f"login-{uuid.uuid4().hex[:8]}@example.com"
    await register(client, email)
    client.cookies.clear()
    assert (await client.get("/api/me")).status_code == 401
    bad = await client.post("/api/auth/login", json={"email": email, "password": "wrong-password-1"})
    assert bad.status_code == 401
    unknown = await client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"})
    assert unknown.status_code == 401 and unknown.json() == bad.json()  # no account enumeration
    ok = await client.post("/api/auth/login", json={"email": email, "password": "correct-horse-42"})
    assert ok.status_code == 200
    assert (await client.get("/api/me")).status_code == 200


async def test_bearer_token_also_accepted(client: httpx.AsyncClient) -> None:
    await register(client)
    token = client.cookies["jp_access"]
    client.cookies.clear()
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


async def test_refresh_and_logout_all_revokes_tokens(client: httpx.AsyncClient) -> None:
    await register(client)
    old_access = client.cookies["jp_access"]
    # Refresh cookie is scoped to /api/auth, so httpx sends it only there.
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 200
    assert (await client.post("/api/auth/logout-all")).status_code == 204
    r = await client.get("/api/me", headers={"Authorization": f"Bearer {old_access}"})
    assert r.status_code == 401


async def test_garbage_token_rejected(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


async def test_tos_ack(user_client: httpx.AsyncClient) -> None:
    assert (await user_client.post("/api/me/tos-ack", json={"accept": False})).status_code == 400
    r = await user_client.post("/api/me/tos-ack", json={"accept": True})
    assert r.status_code == 200 and r.json()["tos_ack_at"] is not None
