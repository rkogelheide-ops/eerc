# gunicorn.conf.py - settings for gunicorn, the production web server
#
# What this file does:
#   Flask's built-in server (used by "python -m catalogue.web") is meant
#   for development only: it handles little traffic and is not hardened.
#   gunicorn is a production-grade server that runs our Flask app. The
#   runtime image starts it with:
#       gunicorn "catalogue.web:create_app()"
#   ("catalogue.web:create_app()" = in the package catalogue.web, call the
#   function create_app() to get the Flask app.)
#
#   gunicorn finds this file automatically: it looks for "gunicorn.conf.py"
#   in the current folder (/app in the container). It is a normal Python
#   file; every module-level variable is one gunicorn setting.
#
#   Like the rest of the project, it is configured through environment
#   variables.

import os

# Address and port to listen on. The defaults are 127.0.0.1 (this machine
# only) and port 5000. The Docker image sets HOST=0.0.0.0, which is needed
# inside a container so connections from outside can reach the app.
bind = f"{os.environ.get('HOST', '127.0.0.1')}:{os.environ.get('PORT', '5000')}"

# Number of worker processes. Each worker handles requests on its own, so
# several workers can serve several requests at the same time. 2 is enough
# for a small app. WEB_CONCURRENCY is the variable name gunicorn itself
# knows for this; set it to change the number without touching the code.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))

# No access log: gunicorn's line contains the client IP. The app writes one
# JSON record per request itself (catalogue/obs.py, #80); in a container,
# standard output shows up in "docker compose logs" and in Log Analytics.
accesslog = None


def on_starting(server):
    """JSON logs in the master process (it loads the app, see preload_app)."""
    from catalogue.obs import configure_logging

    configure_logging()


def post_fork(server, worker):
    """JSON logs in every worker process too."""
    from catalogue.obs import configure_logging

    configure_logging()

# Load the app ONCE in the gunicorn "master" process, before it starts
# ("forks") the worker processes. Without this, every worker would import
# the catalogue and call create_app() on its own; loading once saves
# start-up time and memory.
#
# Forking after loading is safe for this app: create_app() opens no
# database connection. Each request opens its own connection on first use
# (get_db() in catalogue/web/__init__.py), so the workers never share a
# connection inherited from the master.
preload_app = True
