FROM mcr.microsoft.com/devcontainers/python:1-3.11-bookworm

# The base image ships a Yarn apt source with an expired signing key,
# which breaks every `apt-get update`. We don't use Yarn, so remove it.
RUN grep -rl yarnpkg /etc/apt/sources.list.d/ | xargs -r rm -f \
 && apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
EOF