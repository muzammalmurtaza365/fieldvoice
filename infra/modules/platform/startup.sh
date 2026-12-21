#!/bin/sh
# Runs on every boot. Installs Docker, Compose and the Ops Agent only if missing.
# The application itself is deployed by deploy/ (blue/green), not by this script.
set -eu

if ! command -v docker >/dev/null 2>&1; then
  apt-get update
  apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
    >/etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

# Container logs go to Cloud Logging, where the log-based alerts read them.
if [ ! -f /etc/docker/daemon.json ]; then
  echo '{"log-driver": "gcplogs"}' >/etc/docker/daemon.json
  systemctl restart docker
fi

if ! systemctl is-active --quiet google-cloud-ops-agent; then
  curl -fsSL https://dl.google.com/cloudagents/add-google-cloud-ops-agent-repo.sh | bash -s -- --also-install
fi
