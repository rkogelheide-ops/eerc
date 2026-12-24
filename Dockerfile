# Dockerfile - build instructions for the catalogue's container image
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
#   docker build -t eerc .
#   ("-t" gives the image a name, "." = use the current folder)
# Without "--target", Docker builds the LAST stage of the file. That is why
# "runtime" comes last: a plain "docker build ." gives the app image, never
# the much larger test image.


# This Dockerfile has three "stages" (a "multi-stage build"):
#   base    - Python plus the packages from requirements.txt. No code yet.
#             The other two stages both start from here.
#   test    - base + the test tools (pytest, a browser) + our code.
#             Only used to run the tests.
#   runtime - base + our code, started with gunicorn. This is what runs
#             in Docker locally (compose.yaml) and in Azure (staging and
#             production).
# A stage starts with "FROM ... AS <name>". compose.yaml chooses the stage
# with "target:". Keeping the test tools in their own stage means the
# runtime image stays small and contains no test-only software.
#
# Why "test" does not build on top of "runtime":
#   runtime copies our code ("COPY . ."). Every change to any file - a test,
#   the README - changes that layer, and Docker then rebuilds EVERYTHING
#   after it. If test came after runtime, each change would download and
#   install pytest and Chromium again (minutes instead of seconds). With
#   both stages starting from "base", the slow steps only re-run when
#   requirements change, and copying the code is always the last, cheap step.


# ============================================================================
# Stage 1: base
# ============================================================================

# Base image: the official Python image, version 3.15 (same as the
# pip-audit job in .github/workflows/ci.yml). "slim" is a smaller variant with only what Python needs, which
# means faster downloads and fewer programs that could have security holes.
FROM python:3.15-slim AS base

# Environment variables for Python inside the container:
#   PYTHONDONTWRITEBYTECODE=1 -> do not write __pycache__ folders
#   PYTHONUNBUFFERED=1        -> print output immediately, so it shows up in
#                                "docker compose logs" without delay
ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1

# Working directory inside the container. All following commands run here,
# and the app's files end up here. The folder is created if it is missing.
WORKDIR /app

# Install the Python packages BEFORE any code is copied.
# Reason: the layer cache. requirements.txt rarely changes, the code changes
# all the time. In this order, the slow "pip install" step is taken from the
# cache unless requirements.txt itself changed.
#   --no-cache-dir -> do not keep pip's download cache in the image (smaller)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Security: do not run the app as "root" (the all-powerful admin user).
# If an attacker ever took over the app, they would only have the rights of
# this restricted user. "useradd" creates a user without a password.
# (Switching to this user with "USER appuser" happens in each stage below,
# after the steps that still need root.)
RUN useradd --create-home appuser


# ============================================================================
# Stage 2: test
# ============================================================================
# base + the tools needed to run tests.
# Build and run it with:  docker compose run --rm test

FROM base AS test

# Where Playwright stores the downloaded browser. By default it would go to
# the home folder of the user running the install (root). A fixed folder
# outside any home folder can be read by appuser later as well.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Playwright's own helper program (a bundled Node.js) needs the system
# library libatomic1, which the "slim" image leaves out. Install it with
# Debian's package manager apt:
#   apt-get update                 download the current package list
#   --no-install-recommends        only what is really needed
#   rm -rf /var/lib/apt/lists/*    delete the package list again (smaller image)
RUN apt-get update     && apt-get install -y --no-install-recommends libatomic1     && rm -rf /var/lib/apt/lists/*

# Install the test packages (pytest, Playwright, ...).
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt

# Download Chromium, the browser for the browser tests.
#   --with-deps  also installs the Linux system libraries Chromium needs
#                (fonts, graphics libraries, ...), via the package manager.
# This is the slow, large step (several hundred MB). Thanks to the layer
# cache it only runs again when requirements-dev.txt (or a step above)
# changes - not when our code changes.
RUN playwright install --with-deps chromium

# Our code comes LAST, so changing it only redoes this quick step.
# (compose.yaml additionally mounts the project folder over /app, so the
# tests always see the current files; this copy makes the image complete
# on its own as well.) Files listed in .dockerignore are left out.
COPY . .

# Back to the unprivileged user for running the tests.
USER appuser

# Running this stage runs all tests. Extra arguments replace this command,
# e.g. "docker compose run --rm test pytest tests/unit".
CMD ["pytest"]


# ============================================================================
# Stage 3: runtime  (last stage = what "docker build ." builds by default)
# ============================================================================

FROM base AS runtime

# Copy the project into /app. Files listed in .dockerignore (e.g. .venv,
# .git) are left out.
COPY . .

USER appuser

# Documentation only: the app listens on port 5000 inside the container.
# The actual mapping to your computer's port is in compose.yaml ("ports").
EXPOSE 5000

# Code version (the commit sha) for the JSON logs (catalogue/obs.py, #80);
# infra/scripts/ensure_image.sh passes it, local builds keep "dev". Last, so a
# new sha only rebuilds this layer.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

# Default settings. compose.yaml (or a hosting provider) can override them.
#   HOST=0.0.0.0 is required inside a container: 127.0.0.1 would only accept
#   connections from INSIDE the container itself, so the browser on your
#   computer could not reach the app.
ENV HOST=0.0.0.0     PORT=5000

# The command that runs when the container starts.
# gunicorn is a production web server. It reads its settings (address,
# number of workers, logging) from gunicorn.conf.py and starts the catalogue
# website by calling create_app() in catalogue/web/__init__.py. compose.yaml
# overrides this command for local development, where Flask's development
# server with auto-reload is more convenient. The Azure job runs the same
# image with "python -m catalogue.jobs ..." instead.
CMD ["gunicorn", "catalogue.web:create_app()"]
