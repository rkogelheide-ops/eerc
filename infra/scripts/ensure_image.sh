#!/usr/bin/env bash
# ensure_image.sh - build and push an image unless the registry already has it
#
# Usage:
#   bash infra/scripts/ensure_image.sh <image>
# Example:
#   bash infra/scripts/ensure_image.sh myregistry.azurecr.io/catalogue:<sha>
#
# Reads ACR_NAME (the registry's name, without .azurecr.io) from the
# environment. Images are tagged with the commit, so an existing tag holds
# exactly that commit's code and building it again would only cost minutes.
# Builds the "runtime" stage of the Dockerfile from the checked-out code.

set -euo pipefail

if [ $# -ne 1 ]; then
  echo "Usage: $0 <image>" >&2
  exit 2
fi
image="$1"
: "${ACR_NAME:?ACR_NAME must be set}"

# "<server>/catalogue:<tag>" -> "catalogue:<tag>", the name inside the registry.
name="${image#*/}"

if az acr manifest show --registry "$ACR_NAME" --name "$name" --output none 2>/dev/null; then
  echo "Image ${image} is in the registry already"
  exit 0
fi

echo "Building ${image}"
az acr login --name "$ACR_NAME"
# The tag is the commit sha; the image reports it as its version (catalogue/obs.py).
docker build --target runtime --build-arg APP_VERSION="${image##*:}" -t "$image" .
docker push "$image"
