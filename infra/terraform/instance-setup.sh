#!/bin/bash
# Runs once, as root, when the instance is created. It installs Docker only and contains no secrets.
set -euxo pipefail
dnf install -y docker unzip

plugins=/usr/local/lib/docker/cli-plugins
mkdir -p "$plugins"
install_plugin() { # name, url, sha256
  curl -fsSL -o "$plugins/$1" "$2"
  echo "$3  $plugins/$1" | sha256sum -c -
  chmod 0755 "$plugins/$1"
}
install_plugin docker-compose \
  https://github.com/docker/compose/releases/download/v5.8.1/docker-compose-linux-x86_64 \
  cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359
install_plugin docker-buildx \
  https://github.com/docker/buildx/releases/download/v0.39.1/buildx-v0.39.1.linux-amd64 \
  903090816da68f8bc1a2ff5346dd163a5adacfce4548d003c75df42cd47a9bf4

systemctl enable --now docker
