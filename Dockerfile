# Apple has rejected Android-ADI anisette since 2026-10 (-29003 at provisioning,
# -80045 at login), so the original Dadoum server can no longer sign in to SideStore.
# Run fdkevin0/anisette-server-rs (GPL-2.0) with the macOS CoreADI backend instead.
# Same v3 API (/v3/client_info, /v3/get_headers, /v3/provisioning_session).
# See Dadoum/anisette-v3-server#61, #62, #65. Old Dockerfile: Dockerfile.dadoum-android
FROM ghcr.io/fdkevin0/anisette-server-rs@sha256:98e537ffa506834c9cad675da4e300659e33ffe964ecd8ce59ba0f74d2edf5c6
ENV ANISETTE_BACKEND=macos \
    ANISETTE_V3_ONLY=true \
    ANISETTE_LISTEN=0.0.0.0:6969 \
    ANISETTE_TIMEZONE=UTC
EXPOSE 6969
