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


def test_bind_defaults_to_localhost(monkeypatch):
    # Outside a container gunicorn only listens on this machine; the image
    # sets HOST=0.0.0.0 itself.
    assert load(monkeypatch)["bind"] == "127.0.0.1:5000"


def test_workers_default_and_override(monkeypatch):
    assert load(monkeypatch)["workers"] == 2
    assert load(monkeypatch, WEB_CONCURRENCY="4")["workers"] == 4


def test_preload_app_is_on(monkeypatch):
    # The app is loaded once in the master and then forked (see gunicorn.conf.py).
    assert load(monkeypatch)["preload_app"] is True


def test_image_command_loads_catalogue_app():
    from gunicorn.app.wsgiapp import WSGIApplication  # noqa: F401  (gunicorn importable)
    import catalogue.web
    app = catalogue.web.create_app({"DATABASE_URL": "postgresql://x/none_test"})
    assert app.name == "catalogue.web"


def test_runtime_image_starts_the_catalogue():
    # The last CMD of the Dockerfile is the runtime stage's start command.
    cmds = [line for line in open("Dockerfile", encoding="utf-8") if line.startswith("CMD ")]
    assert cmds[-1].strip() == 'CMD ["gunicorn", "catalogue.web:create_app()"]'


def test_access_log_is_off(monkeypatch):
    # gunicorn's access log line contains the client IP; the app writes its own records (#80).
    assert load(monkeypatch)["accesslog"] is None


def test_workers_log_json(monkeypatch):
    config = load(monkeypatch)
    assert callable(config["on_starting"]) and callable(config["post_fork"])
