"""Run the development server: python -m catalogue.web"""

import os

from catalogue.web import create_app

app = create_app()
app.run(
    host=os.environ.get("HOST") or "127.0.0.1",
    port=int(os.environ.get("PORT") or 5001),
    debug=app.config["APP_ENV"] == "development",
)
