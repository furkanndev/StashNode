#!/bin/sh
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

mkdir -p /app/downloads/instagram /app/downloads/instagram/stories /app/downloads/x /app/downloads/facebook /app/downloads/youtube /app/config/cookies /app/data/tmp

if [ "$(id -u)" = "0" ] && [ "$PUID" != "0" ]; then
    if ! getent group "$PGID" >/dev/null 2>&1; then
        groupadd -g "$PGID" stashnode
    fi
    if ! getent passwd "$PUID" >/dev/null 2>&1; then
        useradd -u "$PUID" -g "$PGID" -M -s /sbin/nologin stashnode
    fi

    # Fix top-level bind-mount directories and internal data dir so non-root worker can write cleanly
    chown "$PUID:$PGID" /app/downloads /app/downloads/instagram /app/downloads/instagram/stories /app/downloads/x /app/downloads/facebook /app/downloads/youtube /app/config /app/config/cookies
    chown -R "$PUID:$PGID" /app/data

    exec gosu "$PUID:$PGID" "$@"
fi

exec "$@"
