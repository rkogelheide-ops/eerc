# app.py - web server (the "backend" / service layer)
#
# What this file does:
#   The browser cannot read the database directly. Instead it sends HTTP
#   requests to this server, e.g. "give me all items" or "add Pizza".
#   This file receives those requests, checks them, asks database.py to
#   read or change the data, and sends back an answer (mostly JSON).
#
# Flask is a small Python framework for web servers. You write normal
# Python functions and tell Flask which URL ("route") each one handles.
#
# Configuration comes from environment variables, so the same code runs
# in every environment:
#   APP_ENV        development | staging | production   (default: development)
#   DATABASE_URL   PostgreSQL connection string           (required, see README.md)
#   HOST, PORT     where the server listens               (default: 127.0.0.1:5000)
#
# Setting an environment variable for one run, e.g. in PowerShell:
#   $env:PORT = "8000"; .venv\Scripts\python app.py
#
# Start the server:  .venv\Scripts\python app.py
# Then open:         http://localhost:5000
# Stop it with:      Ctrl + C


# --- Imports ----------------------------------------------------------------

import os   # read environment variables

# From the Flask package we need:
#   Flask    - the class for the app itself
#   request  - the incoming request (data sent by the browser)
#   jsonify  - turns Python lists/dicts into a JSON response
from flask import Flask, Blueprint, current_app, request, jsonify

# Our own file database.py. Its functions are used as database.xyz(...).
import database


# --- Configuration ----------------------------------------------------------

# Which environment are we running in? Only used for the debug switch at
# the bottom and the /health check. Default: "development".
APP_ENV = os.environ.get("APP_ENV", "development")

# A "Blueprint" is a collection of routes that is not an app yet.
# The routes below are registered on this blueprint; create_app() at the
# bottom builds the actual app and attaches the blueprint to it.
#
# Why not create the app right here, at the top level of the file?
# Then simply importing app.py would already create the app and connect
# to the database. Tests could not swap the database or choose a test
# database first. With a function that builds the app on request (the
# "application factory" pattern, Flask's recommended way), the caller
# decides WHEN the app is created - after tests have prepared everything.
bp = Blueprint("favorites", __name__)


# --- Routes -----------------------------------------------------------------
# A route connects a URL (and an HTTP method) to a Python function.
# "@bp.route(...)" written above a function is a "decorator": it registers
# the function on the blueprint (and through it, later, on the app). When a
# request for that URL arrives, Flask calls the function and sends whatever
# it returns back to the browser.
#
# HTTP methods used here:
#   GET    - read data, changes nothing
#   POST   - create something new
#   DELETE - remove something
# Without "methods=[...]", a route only accepts GET.


# Start page: serve the HTML file.
# When you open http://localhost:5000/ the browser requests "/".
# send_static_file() sends static/index.html. That page then loads
# style.css and script.js on its own.
@bp.route("/")
def index():
    return current_app.send_static_file("index.html")


# Simple health check, useful for staging/production monitoring.
# A monitoring tool can call /health regularly: if the answer is
# {"status": "ok"}, the server is running. "env" shows which environment
# answered, so you can tell staging and production apart.
@bp.route("/health")
def health():
    return jsonify({"status": "ok", "env": APP_ENV})


# GET: return all items.
# script.js calls this when the page loads.
# Response example: [{"id": 1, "name": "Pizza"}, {"id": 2, "name": "Dogs"}]
@bp.route("/api/items", methods=["GET"])
def list_items():
    return jsonify(database.get_all_items())


# POST: add a new item.
# The same URL as above, but with a different method -> a different function.
# The browser sends JSON in the request body, e.g. {"name": "Pizza"}.
@bp.route("/api/items", methods=["POST"])
def create_item():
    # Read the JSON body.
    #   silent=True -> return None instead of raising an error if the body
    #                  is missing or not valid JSON
    #   or {}       -> in that case use an empty dict, so the next line works
    data = request.get_json(silent=True) or {}

    # Get the name defensively - never trust data coming from outside:
    #   data.get("name", "") -> "" if the key "name" is missing
    #   str(...)             -> make sure it is text, even if a number was sent
    #   .strip()             -> remove spaces at the start and end
    name = str(data.get("name", "")).strip()

    # Validation: reject empty names.
    # Returning a tuple (body, status code) sets the HTTP status.
    # 400 = "Bad Request": the client sent something invalid.
    # script.js shows the "error" text to the user.
    if name == "":
        return jsonify({"error": "Name must not be empty"}), 400

    database.add_item(name)

    # Send back the complete, updated list, so the browser can redraw it
    # without a second request.
    return jsonify(database.get_all_items()), 201  # 201 = created


# DELETE: remove an item, e.g. /api/items/3
# <int:item_id> is a variable part of the URL:
#   - "int:" means only whole numbers match; /api/items/abc gives 404
#   - Flask converts it to an int and passes it as the item_id parameter
@bp.route("/api/items/<int:item_id>", methods=["DELETE"])
def remove_item(item_id):
    database.delete_item(item_id)
    # Again: return the updated list. No explicit status means 200 = "OK".
    return jsonify(database.get_all_items())


# --- Application factory ----------------------------------------------------

def create_app():
    """Build and return the Flask app.

    Called once per server process: by the local development server
    ("python app.py", see below), and in the container image by gunicorn
    ("app:create_app()"). With preload_app = True in gunicorn.conf.py that
    is once in the gunicorn master process, before it starts the workers.
    The tests call it too, after they have chosen the database.
    """
    # Create the Flask app.
    # __name__ is the name of this module. Flask uses it to find files that
    # belong to the app. By default it serves everything in the "static"
    # folder next to this file under the URL /static/..., e.g.
    # /static/style.css.
    app = Flask(__name__)

    # Attach all routes defined on the blueprint above.
    app.register_blueprint(bp)

    # Make sure the table exists before the first request.
    database.create_table()

    return app


# --- Start the server -------------------------------------------------------
# This block only runs when the file is started directly
# ("python app.py"), not when another file imports it.
# Python sets __name__ to "__main__" for the file that was started.
if __name__ == "__main__":
    create_app().run(
        # HOST 127.0.0.1 ("localhost") = only reachable from this computer.
        # 0.0.0.0 would make it reachable from other devices in the network.
        host=os.environ.get("HOST", "127.0.0.1"),
        # Environment variables are always text, so convert the port to int.
        port=int(os.environ.get("PORT", "5000")),
        # Debug mode reloads the server automatically when you save a file
        # and shows detailed error pages in the browser. Those error pages
        # reveal internals and even allow running code, so it must never
        # be on outside development.
        debug=(APP_ENV == "development"),  # never run debug mode outside development
    )
    # Note: app.run() starts Flask's built-in development server. That is
    # what "python app.py" uses for local development. The container image
    # (Dockerfile, also in Azure) does not run this block: it starts the
    # production server gunicorn instead (see gunicorn.conf.py).
