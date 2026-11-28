# gunicorn.conf.py - settings for gunicorn, the production web server
#
# What this file does:
#   Flask's built-in server (used by "python app.py") is meant for
#   development only: it handles little traffic and is not hardened.
#   gunicorn is a production-grade server that runs our Flask app. The
#   runtime image starts it with:
#       gunicorn "app:create_app()"
#   ("app:create_app()" = in module app.py, call the function create_app()
#   to get the Flask app.)
#
#   gunicorn finds this file automatically: it looks for "gunicorn.conf.py"
#   in the current folder (/app in the container). It is a normal Python
#   file; every module-level variable is one gunicorn setting.
#
#   Like the rest of the project, it is configured through environment
#   variables, with defaults that match app.py.

import os

# Address and port to listen on, from the same variables as app.py.
# The defaults are also the same as in app.py: 127.0.0.1 (this machine
# only) and port 5000. The Docker image sets HOST=0.0.0.0, which is needed
# inside a container so connections from outside can reach the app.
bind = f"{os.environ.get('HOST', '127.0.0.1')}:{os.environ.get('PORT', '5000')}"

# Number of worker processes. Each worker handles requests on its own, so
# several workers can serve several requests at the same time. 2 is enough
# for a small app. WEB_CONCURRENCY is the variable name gunicorn itself
# knows for this; set it to change the number without touching the code.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))

# Write one log line per request to standard output ("-"). In a container,
# everything printed there shows up in "docker compose logs" and in the
# hosting provider's log view.
accesslog = "-"

# Load the app ONCE in the gunicorn "master" process, before it starts
# ("forks") the worker processes. Without this, every worker would import
# app.py and call create_app() on its own.
#
# Why it matters here: create_app() also calls create_table(), which runs
# "CREATE TABLE IF NOT EXISTS" in the database. On a fresh, empty database,
# several workers doing that at the same moment can collide (PostgreSQL may
# report a duplicate-table error for the loser of the race). With
# preload_app the statement runs exactly once, in the master.
#
# Forking after loading is safe for this app: it does not keep a database
# connection open between requests - database.py opens a new connection
# for each request - so the workers do not share a connection inherited
# from the master.
preload_app = True
