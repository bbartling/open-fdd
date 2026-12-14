#!/usr/bin/env bash
# CI helper: install libxml2/libxslt headers for building lxml when pip has no wheel.
# Ubuntu 24.04 GitHub runners register packages.microsoft.com; that mirror sometimes
# returns 403 and makes apt-get update fail even though these packages are from Ubuntu main.
set -euo pipefail

shopt -s nullglob
for f in /etc/apt/sources.list.d/*microsoft*; do
  if [ -e "$f" ] && [[ "$f" != *.disabled ]]; then
    sudo mv "$f" "${f}.disabled"
  fi
done
shopt -u nullglob

for attempt in 1 2 3; do
  if sudo apt-get update -qq; then
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libxml2-dev libxslt1-dev
    exit 0
  fi
  if [ "$attempt" -eq 3 ]; then
    echo "apt-get update failed after 3 attempts" >&2
    exit 1
  fi
  sleep 15
done