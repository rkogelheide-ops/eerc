"""/health/db against the test database (#80)."""


def test_health_db_ok(web):
    resp = web.get("/health/db")
    assert resp.status_code == 200
    assert resp.json["status"] == "ok" and resp.json["db_ms"] >= 0
    assert "Cache-Control" not in resp.headers
