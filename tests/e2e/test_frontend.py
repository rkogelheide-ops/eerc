# tests/e2e/test_frontend.py - browser tests ("end-to-end" tests)
#
# What is an end-to-end (e2e) test?
#   It uses the app the way a person does: a real browser (Chromium, without
#   a visible window = "headless") opens the page, types and clicks. Every
#   layer takes part: HTML, CSS, JavaScript in script.js, the Flask server
#   and the database. It is the slowest kind of test, but the only one that
#   notices when e.g. a button in index.html no longer calls the right
#   JavaScript function.
#
# Tools:
#   - "page" is a fixture from pytest-playwright: one browser tab, fresh for
#     every test.
#   - "live_server_url" (tests/e2e/conftest.py) starts the app with an empty
#     test database and returns its address.
#   - page.locator("#item-list li") selects elements with a CSS selector,
#     the same syntax as in style.css: "#id", ".class", "tag".
#   - expect(...) checks something and WAITS up to 5 seconds until it is
#     true. That matters, because the page updates only after the server has
#     answered; checking immediately would fail randomly ("flaky test").

from playwright.sync_api import expect


def test_add_and_delete_item(page, live_server_url):
    page.goto(live_server_url)

    # Type a name and click "Add".
    page.fill("#item-input", "Pizza")
    page.click("#add-button")

    # The list now has exactly one entry, showing the name.
    items = page.locator("#item-list li")
    expect(items).to_have_count(1)
    expect(items.first).to_contain_text("Pizza")
    expect(page.locator("#message")).to_have_text("Saved!")

    # Click the delete button inside that entry: the list is empty again.
    items.first.locator("button.delete").click()
    expect(items).to_have_count(0)
    expect(page.locator("#message")).to_have_text("Deleted!")


def test_empty_name_shows_error(page, live_server_url):
    page.goto(live_server_url)

    # Click "Add" without typing anything.
    page.click("#add-button")

    # The server's error message is shown, and nothing was added.
    expect(page.locator("#message")).to_have_text("Error: Name must not be empty")
    expect(page.locator("#item-list li")).to_have_count(0)


def test_enter_key_adds_item(page, live_server_url):
    page.goto(live_server_url)

    # Pressing Enter in the text field works like clicking "Add".
    page.fill("#item-input", "Dogs")
    page.press("#item-input", "Enter")

    expect(page.locator("#item-list li")).to_have_count(1)
