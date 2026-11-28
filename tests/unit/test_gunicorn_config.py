# tests/unit/test_gunicorn_config.py - tests for gunicorn.conf.py
#
# gunicorn is the production web server in the runtime image. It reads its
# settings from gunicorn.conf.py, a normal Python file whose module-level
# variables ("bind", "workers", ...) are the settings. The values come from
# environment variables, so these tests set (or remove) variables and then
# run the file to see what it produces.
#
# runpy.run_path() executes the file and returns its variables as a dict.
# monkeypatch (a pytest helper) changes environment variables for one test
# only and restores them afterwards.

import runpy


def load(monkeypatch, **env):
    # Start from a clean slate: remove the variables the config reads, so a
    # value set on the machine running the tests cannot change the result.
    for key in ("HOST", "PORT", "WEB_CONCURRENCY"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return runpy.run_path("gunicorn.conf.py")


def test_bind_uses_host_and_port(monkeypatch):
    assert load(monkeypatch, HOST="0.0.0.0", PORT="8000")["bind"] == "0.0.0.0:8000"


def test_bind_defaults_match_app_py(monkeypatch):
    # Same defaults as the __main__ block in app.py.
    assert load(monkeypatch)["bind"] == "127.0.0.1:5000"


def test_workers_default_and_override(monkeypatch):
    assert load(monkeypatch)["workers"] == 2
    assert load(monkeypatch, WEB_CONCURRENCY="4")["workers"] == 4


def test_preload_app_is_on(monkeypatch):
    # create_app() (and with it create_table()) must run once in the master,
    # not in every worker at the same time (see gunicorn.conf.py).
    assert load(monkeypatch)["preload_app"] is True
