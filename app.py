# app.py - web server (the "backend" / service layer)
#
# Configuration comes from environment variables, so the same code runs
# in every environment:
#   APP_ENV        development | staging | production   (default: development)
#   DATABASE_PATH  path to the SQLite file               (default: app.db)
#   HOST, PORT     where the server listens               (default: 127.0.0.1:5000)

import os

from flask import Flask, request, jsonify

import database

APP_ENV = os.environ.get("APP_ENV", "development")

app = Flask(__name__)

# Make sure the table exists before the first request.
database.create_table()


# Start page: serve the HTML file.
@app.route("/")
def index():
    return app.send_static_file("index.html")


# Simple health check, useful for staging/production monitoring.
@app.route("/health")
def health():
    return jsonify({"status": "ok", "env": APP_ENV})


# GET: return all items.
@app.route("/api/items", methods=["GET"])
def list_items():
    return jsonify(database.get_all_items())


# POST: add a new item.
@app.route("/api/items", methods=["POST"])
def create_item():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()

    if name == "":
        return jsonify({"error": "Name must not be empty"}), 400

    database.add_item(name)
    return jsonify(database.get_all_items()), 201  # 201 = created


# DELETE: remove an item, e.g. /api/items/3
@app.route("/api/items/<int:item_id>", methods=["DELETE"])
def remove_item(item_id):
    database.delete_item(item_id)
    return jsonify(database.get_all_items())


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=(APP_ENV == "development"),  # never run debug mode outside development
    )
