#!/bin/sh
set -eu

export ANISETTE_LISTEN="127.0.0.1:6968"
export ANISETTE_BACKEND="${ANISETTE_BACKEND:-windows}"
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
