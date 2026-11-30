import time

from tests.conftest import init_data


def test_owner_ok(client):
    r = client.get("/api/v1/me")
    assert r.status_code == 200
    assert r.json()["telegram_id"] == 111


def test_missing_header(anon):
    assert anon.get("/api/v1/me").status_code == 401


def test_wrong_scheme(anon):
    assert anon.get("/api/v1/me", headers={"Authorization": "Bearer " + init_data()}).status_code == 401


def test_other_user_forbidden(anon):
    r = anon.get("/api/v1/me", headers={"Authorization": "tma " + init_data(user_id=999)})
    assert r.status_code == 403
    assert "settings" not in r.text


def test_bad_signature(anon):
    forged = init_data(token="999999:other-bot-token")
    assert anon.get("/api/v1/me", headers={"Authorization": "tma " + forged}).status_code == 401


def test_tampered_user(anon):
    good = init_data(user_id=999)
    tampered = good.replace("999", "111")
    assert anon.get("/api/v1/me", headers={"Authorization": "tma " + tampered}).status_code == 401


def test_expired(anon):
    old = init_data(auth_date=int(time.time()) - 2 * 86400)
    assert anon.get("/api/v1/me", headers={"Authorization": "tma " + old}).status_code == 401


def test_future_auth_date(anon):
    fut = init_data(auth_date=int(time.time()) + 3600)
    assert anon.get("/api/v1/me", headers={"Authorization": "tma " + fut}).status_code == 401


def test_garbage(anon):
    for h in ["tma ", "tma %%%", "tma hash=abc", "tma " + "a=" * 3000]:
        assert anon.get("/api/v1/me", headers={"Authorization": h}).status_code == 401


def test_every_api_route_requires_auth(app, anon):
    """Ни один маршрут /api/ не должен отвечать без подписи (перечисляем по схеме OpenAPI)."""
    checked = 0
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        url = path
        for p in ("{wallet_id}", "{tx_id}", "{category_id}"):
            url = url.replace(p, "1")
        assert "{" not in url, path
        for method in ops:
            r = anon.request(method.upper(), url)
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
            checked += 1
    assert checked > 20


def test_health_open_and_empty(anon):
    r = anon.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_docs_disabled_in_production(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("FINTRACK_ENV", "production")
    get_settings.cache_clear()
    try:
        c = TestClient(create_app())
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.setenv("FINTRACK_ENV", "test")
        get_settings.cache_clear()


def test_security_headers(client):
    r = client.get("/api/v1/me")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_validation_error_does_not_echo_input(client):
    r = client.post("/api/v1/wallets", json={"name": "X", "type": "card", "opening_balance": "секрет-123"})
    assert r.status_code == 422
    assert "секрет-123" not in r.text


def test_rate_limiter_unit():
    from app.security.ratelimit import RateLimiter

    rl = RateLimiter(per_minute=3)
    assert all(rl.allow("ip", now=0) for _ in range(3))
    assert not rl.allow("ip", now=0)
    assert rl.allow("ip", now=20)  # +1 токен через 20 с
