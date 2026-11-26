# tests/e2e/conftest.py - fixtures for the browser tests
#
# The browser needs a REAL web server to talk to (Flask's test client only
# works inside Python). So for each test we start the app on a real port,
# inside the test container, in a background thread.

import threading

import pytest
from werkzeug.serving import make_server

from app import create_app


@pytest.fixture
def live_server_url(clean_db):
    """Start the app with an empty test database; return its address.

    - clean_db (tests/conftest.py) empties the test database first.
    - make_server(host, port, app) creates a web server for the app.
      Port 0 means "pick any free port" - so tests never clash with another
      program already using e.g. port 5000.
    - The server runs in a separate thread (a second line of execution in
      the same program), because serve_forever() never returns on its own.
      daemon=True: the thread does not keep Python alive at the end.
    - "yield" hands the URL to the test. After the test is finished, the
      code below the yield runs: it stops the server and closes its port.
    - threaded=True: handle each browser connection in its own thread.
      Browsers open extra connections in advance; a single-threaded server
      could wait on such an idle connection and hang the test.
    """
    server = make_server("127.0.0.1", 0, create_app(), threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield f"http://127.0.0.1:{server.server_port}"

    server.shutdown()
    thread.join()
    server.server_close()
