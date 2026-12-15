#!/usr/bin/env bash
# CI helper: install libxml2/libxslt headers for building lxml when pip has no wheel.
# Ubuntu 24.04 GitHub runners register packages.microsoft.com; that mirror sometimes
# returns 403 and makes apt-get update fail even though these packages are from Ubuntu main.
# ubuntu-26.04 runners on AWS may ship with an empty /etc/apt/sources.list.d/ubuntu.sources
# (actions/runner-images#15501); apt then cannot locate libxslt1-dev or any Ubuntu package.
set -euo pipefail

repair_empty_ubuntu_sources() {
  local sources=/etc/apt/sources.list.d/ubuntu.sources
  if [[ ! -f "$sources" ]] || [[ -s "$sources" ]]; then
    return 0
  fi
  # shellcheck disable=SC1091
  local codename
  codename="$(. /etc/os-release && printf '%s' "${VERSION_CODENAME:-}")"
  if [[ -z "$codename" ]]; then
    echo "VERSION_CODENAME missing; cannot repair empty ${sources}" >&2
    exit 1
  fi
  local uris="mirror+file:/etc/apt/apt-mirrors.txt"
  if [[ ! -s /etc/apt/apt-mirrors.txt ]]; then
    uris="http://archive.ubuntu.com/ubuntu/"
  fi
  sudo tee "$sources" >/dev/null <<EOF
Types: deb
URIs: ${uris}
Suites: ${codename} ${codename}-updates ${codename}-backports ${codename}-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
  echo "::notice::Wrote ${sources} again (empty on runner; actions/runner-images#15501)."
}

shopt -s nullglob
for f in /etc/apt/sources.list.d/*microsoft*; do
  if [ -e "$f" ] && [[ "$f" != *.disabled ]]; then
    sudo mv "$f" "${f}.disabled"
  fi
done
shopt -u nullglob

repair_empty_ubuntu_sources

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
