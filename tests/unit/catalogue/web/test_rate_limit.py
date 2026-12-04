# Rate limit per client IP (Flask-Limiter, set up in catalogue/web/__init__.py).
#
# A single crawler must not be able to occupy the website's few workers.
# The tests use tiny limits so a handful of requests reaches them.

from catalogue.web import create_app


def _client(**config):
    app = create_app({"DATABASE_URL": "postgresql://x/none_test", "RATE_LIMIT_DEFAULT": "3 per minute",
                      "RATE_LIMIT_SEARCH": "2 per minute", **config})
    return app.test_client()


def test_fourth_request_is_limited():
    client = _client()
    assert [client.get("/en/imprint").status_code for _ in range(3)] == [200, 200, 200]
    response = client.get("/en/imprint")
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


def test_429_page_is_in_visitor_language():
    client = _client()
    for _ in range(3):
        client.get("/de/imprint")
    html = client.get("/de/imprint").get_data(as_text=True)
    assert "Zu viele Anfragen" in html
    assert '<html lang="de"' in html


def test_health_is_never_limited():
    client = _client()
    assert {client.get("/health").status_code for _ in range(10)} == {200}


def test_static_is_never_limited():
    client = _client()
    assert {client.get("/static/css/catalogue.css").status_code for _ in range(10)} == {200}


def test_clients_are_counted_separately():
    client = _client()
    for _ in range(3):
        client.get("/en/imprint", headers={"X-Forwarded-For": "1.1.1.1"})
    assert client.get("/en/imprint", headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 429
    assert client.get("/en/imprint", headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200


def test_spoofed_forwarded_for_does_not_help():
    # The ingress appends the real client IP as the last entry; a value the
    # client sent itself comes before it and is ignored (ProxyFix x_for=1).
    client = _client()
    for spoof in ("9.9.9.1", "9.9.9.2", "9.9.9.3"):
        client.get("/en/imprint", headers={"X-Forwarded-For": f"{spoof}, 1.1.1.1"})
    response = client.get("/en/imprint", headers={"X-Forwarded-For": "9.9.9.4, 1.1.1.1"})
    assert response.status_code == 429


def test_search_has_its_own_stricter_limit():
    client = _client()
    assert [client.get("/en/search?q=+").status_code for _ in range(2)] == [200, 200]
    assert client.get("/en/search?q=+").status_code == 429


def test_limits_can_be_switched_off():
    client = _client(RATELIMIT_ENABLED=False)
    assert {client.get("/en/imprint").status_code for _ in range(5)} == {200}


def test_limits_are_on_again_after_an_app_without_them():
    # The limiter is one module-level object shared by every app; switching it
    # off for one app must not switch it off for the next (kept after
    # test_limits_can_be_switched_off on purpose).
    _client(RATELIMIT_ENABLED=False)
    client = _client()
    assert [client.get("/en/imprint").status_code for _ in range(4)] == [200, 200, 200, 429]
