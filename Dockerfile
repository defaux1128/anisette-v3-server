# Apple has rejected Android-ADI anisette since 2026-10 (-29003 at provisioning,
# -80045 at login), so the original Dadoum server can no longer sign in to SideStore.
# Run fdkevin0/anisette-server-rs (GPL-2.0) with the macOS CoreADI backend,
# fronted by proxy.py to work around SideStore 0.7.0's 32-char hex identifier bug
# (SideStore/SideStore#1778) and 3s WebSocket stage timeout.
FROM ghcr.io/fdkevin0/anisette-server-rs@sha256:98e537ffa506834c9cad675da4e300659e33ffe964ecd8ce59ba0f74d2edf5c6

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-aiohttp \
    && rm -rf /var/lib/apt/lists/*
COPY proxy.py /opt/proxy.py
COPY entrypoint.sh /opt/entrypoint.sh
RUN sed -i 's/\r$//' /opt/entrypoint.sh /opt/proxy.py \
    && chmod 0755 /opt/entrypoint.sh \
    && chmod 0644 /opt/proxy.py

ENV ANISETTE_BACKEND=windows \
    ANISETTE_V3_ONLY=true \
    ANISETTE_TIMEZONE=UTC \
    PROXY_PORT=6969
USER 10001:10001
EXPOSE 6969
ENTRYPOINT ["/opt/entrypoint.sh"]
