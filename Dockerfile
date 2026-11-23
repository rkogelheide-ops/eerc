# Dockerfile - build instructions for the app's container image
#
# What this file does:
#   compose.yaml starts containers from "images". For PostgreSQL we download
#   a ready-made image. For our own app there is no ready-made image, so this
#   file describes how to BUILD one: start from a Python base image, install
#   the packages from requirements.txt, copy our code in, define how to start.
#
# Docker runs the instructions top to bottom. Each instruction creates a
# "layer". Docker caches layers and only rebuilds from the first one whose
# input changed. That is why the order below matters (see "COPY" notes).
#
# You normally do not run this file yourself: "docker compose up --build"
# builds the image and starts it. To build it on its own:
#   docker build -t favorites-app .
#   ("-t" gives the image a name, "." = use the current folder)


# This Dockerfile has two "stages" (a "multi-stage build"):
#   runtime - the app itself: Python, requirements.txt, our code.
#             This is what runs in development now and in production later.
#   test    - builds ON TOP of runtime and adds the test tools (pytest, a
#             browser). Only used to run the tests.
# A stage starts with "FROM ... AS <name>". compose.yaml chooses the stage
# with "target:". Keeping the test tools in their own stage means the
# runtime image stays small and contains no test-only software.


# ============================================================================
# Stage 1: runtime
# ============================================================================

# Base image: the official Python image, version 3.12 (same as the local
# .venv). "slim" is a smaller variant with only what Python needs, which
# means faster downloads and fewer programs that could have security holes.
FROM python:3.12-slim AS runtime

# Environment variables for Python inside the container:
#   PYTHONDONTWRITEBYTECODE=1 -> do not write __pycache__ folders
#   PYTHONUNBUFFERED=1        -> print output immediately, so it shows up in
#                                "docker compose logs" without delay
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Working directory inside the container. All following commands run here,
# and the app's files end up here. The folder is created if it is missing.
WORKDIR /app

# Install the Python packages FIRST, before copying the rest of the code.
# Reason: the layer cache. requirements.txt rarely changes, the code changes
# all the time. In this order, a code change only rebuilds the last COPY
# layer, and the slow "pip install" step is taken from the cache.
#   --no-cache-dir -> do not keep pip's download cache in the image (smaller)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Now copy the rest of the project into /app.
# Files listed in .dockerignore (e.g. .venv, .git) are left out.
COPY . .

# Security: do not run the app as "root" (the all-powerful admin user).
# If an attacker ever took over the app, they would only have the rights of
# this restricted user. "useradd" creates a user without a password.
RUN useradd --create-home appuser
USER appuser

# Documentation only: the app listens on port 5000 inside the container.
# The actual mapping to your computer's port is in compose.yaml ("ports").
EXPOSE 5000

# Default settings. compose.yaml (or a hosting provider) can override them.
#   HOST=0.0.0.0 is required inside a container: 127.0.0.1 would only accept
#   connections from INSIDE the container itself, so the browser on your
#   computer could not reach the app.
ENV HOST=0.0.0.0 \
    PORT=5000

# The command that runs when the container starts.
# Note: this is Flask's built-in development server. Before deploying to
# production it will be replaced by a proper server (e.g. waitress).
CMD ["python", "app.py"]


# ============================================================================
# Stage 2: test
# ============================================================================
# Everything from the runtime stage, plus the tools needed to run tests.
# Build and run it with:  docker compose run --rm test

FROM runtime AS test

# Installing software needs admin rights, so switch back to root for a
# moment (the runtime stage ended with "USER appuser").
USER root

# Where Playwright stores the downloaded browser. By default it would go to
# the home folder of the user running the install (root). A fixed folder
# outside any home folder can be read by appuser later as well.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Install the test packages (pytest, Playwright, ...).
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt

# Playwright's own helper program (a bundled Node.js) needs the system
# library libatomic1, which the "slim" image leaves out. Install it with
# Debian's package manager apt:
#   apt-get update                 download the current package list
#   --no-install-recommends        only what is really needed
#   rm -rf /var/lib/apt/lists/*    delete the package list again (smaller image)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Download Chromium, the browser for the browser tests.
#   --with-deps  also installs the Linux system libraries Chromium needs
#                (fonts, graphics libraries, ...), via the package manager.
# This is the slow, large step (several hundred MB). Thanks to the layer
# cache it only runs again when requirements-dev.txt changes.
RUN playwright install --with-deps chromium

# Back to the unprivileged user for running the tests.
USER appuser

# Running this stage runs all tests. Extra arguments replace this command,
# e.g. "docker compose run --rm test pytest tests/unit".
CMD ["pytest"]
