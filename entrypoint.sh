#!/bin/sh
set -eu

export ANISETTE_LISTEN="127.0.0.1:6968"
export ANISETTE_BACKEND="${ANISETTE_BACKEND:-macos}"
export ANISETTE_MACOS_CLIENT_INFO="${ANISETTE_MACOS_CLIENT_INFO:-<MacBookPro13,3> <Mac OS X;10.12.6;16G29> <com.apple.AuthKit/1 (com.apple.akd/1.0)>}"
export ANISETTE_MACOS_USER_AGENT="${ANISETTE_MACOS_USER_AGENT:-akd/1.0 CFNetwork/811.5.4 Darwin/16.7.0}"
export ANISETTE_MACOS_V3_ROUTING="${ANISETTE_MACOS_V3_ROUTING:-17106176}"
export ANISETTE_V3_ONLY="${ANISETTE_V3_ONLY:-true}"
export ANISETTE_TIMEZONE="${ANISETTE_TIMEZONE:-UTC}"
export PROXY_PORT="${PROXY_PORT:-6969}"

anisette-server &
BACKEND_PID=$!

# Wait briefly for backend to bind 127.0.0.1:6968
i=0
while [ $i -lt 30 ]; do
    if python3 -c "import socket; s=socket.create_connection(('127.0.0.1', 6968), 1); s.close()" 2>/dev/null; then
        break
    fi
    i=$((i + 1))
    sleep 0.2
done

exec python3 -u /opt/proxy.py
