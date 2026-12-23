import asyncio
import base64
import json
import os
import re
import sys
import aiohttp
from aiohttp import web

UPSTREAM_HTTP = "http://127.0.0.1:6968"
UPSTREAM_WS = "ws://127.0.0.1:6968"
LISTEN_PORT = int(os.environ.get("PROXY_PORT", "6969"))
CLIENT_TIMEOUT = 30.0
HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
}


def log(msg: str):
    print(f"[proxy] {msg}", flush=True)


def normalize_identifier(raw):
    if not isinstance(raw, str):
        return raw, "non-str"
    s = raw.strip()
    # 1. Already canonical 16-byte padded standard Base64
    if len(s) == 24 and s.endswith("=="):
        try:
            b = base64.b64decode(s, validate=True)
            if len(b) == 16 and base64.b64encode(b).decode("ascii") == s:
                return s, "canonical-b64"
        except Exception:
            pass
    # 2. SideStore 0.7.0 bug (#1778): 32-char hex string
    if HEX32_RE.match(s):
        return base64.b64encode(bytes.fromhex(s)).decode("ascii"), "hex32->b64"
    # 3. Hyphenated UUID string
    if UUID_RE.match(s):
        return base64.b64encode(bytes.fromhex(s.replace("-", ""))).decode("ascii"), "uuid->b64"
    # 4. Fallback: non-canonical or >16-byte Base64 (Dadoum compatibility)
    try:
        padded = s + ("=" * ((4 - len(s) % 4) % 4))
        b = base64.b64decode(padded, validate=True)
        if len(b) >= 16:
            return base64.b64encode(b[:16]).decode("ascii"), f"b64({len(b)})->b64(16)"
    except Exception:
        pass
    return raw, "unchanged"


def filter_headers(headers):
    return {k: v for k, v in headers.items() if k.lower() not in HOP_BY_HOP}


async def handle_ws_provisioning(request: web.Request):
    qs = ("?" + request.query_string) if request.query_string else ""
    ws_client = web.WebSocketResponse(max_msg_size=4 * 1024 * 1024)
    await ws_client.prepare(request)
    log(f"WS /v3/provisioning_session{qs} connected (client origin={request.headers.get('Origin', 'none')})")

    try:
        # Stage 1: Ask client for identifier (generous 30s timeout)
        await ws_client.send_str(json.dumps({"result": "GiveIdentifier"}))
        msg1 = await asyncio.wait_for(ws_client.receive(), timeout=CLIENT_TIMEOUT)
        if msg1.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
            log(f"WS closed/unexpected at GiveIdentifier: {msg1.type}")
            return ws_client
        data1 = json.loads(msg1.data if isinstance(msg1.data, str) else msg1.data.decode("utf-8"))
        norm_id, mode = normalize_identifier(data1.get("identifier"))
        log(f"WS identifier normalized ({mode})")

        # Stage 2: Ask client for spim BEFORE opening upstream WS (avoids 3s upstream timeout during Apple startProvisioning)
        await ws_client.send_str(json.dumps({"result": "GiveStartProvisioningData"}))
        msg2 = await asyncio.wait_for(ws_client.receive(), timeout=CLIENT_TIMEOUT)
        if msg2.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
            log(f"WS closed/unexpected at GiveStartProvisioningData: {msg2.type}")
            return ws_client
        data2 = json.loads(msg2.data if isinstance(msg2.data, str) else msg2.data.decode("utf-8"))
        spim = data2.get("spim")
        if not isinstance(spim, str):
            await ws_client.send_str(json.dumps({"result": "StartProvisioningError", "message": "Missing spim"}))
            return ws_client
        log(f"WS got spim (len={len(spim)}), connecting upstream")

        # Now connect upstream without Origin header
        session: aiohttp.ClientSession = request.app["client"]
        async with session.ws_connect(f"{UPSTREAM_WS}/v3/provisioning_session{qs}", max_msg_size=4 * 1024 * 1024) as ws_up:
            # Expect GiveIdentifier
            u1 = json.loads(await asyncio.wait_for(ws_up.receive_str(), timeout=15.0))
            if u1.get("result") != "GiveIdentifier":
                log(f"WS upstream unexpected u1: {u1.get('result')}")
                await ws_client.send_str(json.dumps(u1))
                return ws_client
            await ws_up.send_str(json.dumps({"identifier": norm_id}))

            # Expect GiveStartProvisioningData
            u2 = json.loads(await asyncio.wait_for(ws_up.receive_str(), timeout=15.0))
            if u2.get("result") != "GiveStartProvisioningData":
                log(f"WS upstream unexpected u2: {u2}")
                await ws_client.send_str(json.dumps(u2))
                return ws_client
            await ws_up.send_str(json.dumps({"spim": spim}))

            # Expect GiveEndProvisioningData (contains cpim)
            u3_str = await asyncio.wait_for(ws_up.receive_str(), timeout=35.0)
            u3 = json.loads(u3_str)
            log(f"WS upstream -> {u3.get('result')}")
            await ws_client.send_str(u3_str)
            if u3.get("result") != "GiveEndProvisioningData":
                return ws_client

            # Wait for client ptm/tk
            msg3 = await asyncio.wait_for(ws_client.receive(), timeout=CLIENT_TIMEOUT)
            if msg3.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                log(f"WS closed/unexpected waiting for ptm/tk: {msg3.type}")
                return ws_client
            payload3 = msg3.data if isinstance(msg3.data, str) else msg3.data.decode("utf-8")
            log("WS got ptm/tk from client, forwarding upstream")
            await ws_up.send_str(payload3)

            # Receive ProvisioningSuccess (or error)
            u4_str = await asyncio.wait_for(ws_up.receive_str(), timeout=35.0)
            u4 = json.loads(u4_str)
            log(f"WS upstream final -> {u4.get('result')}")
            await ws_client.send_str(u4_str)
    except asyncio.TimeoutError:
        log("WS client timeout")
        try:
            await ws_client.send_str(json.dumps({"result": "Timeout"}))
        except Exception:
            pass
    except Exception as e:
        log(f"WS error: {type(e).__name__}: {e}")
        try:
            await ws_client.send_str(json.dumps({"result": "EndProvisioningError", "message": str(e)}))
        except Exception:
            pass
    finally:
        await ws_client.close()
    return ws_client


async def handle_get_headers(request: web.Request):
    qs = ("?" + request.query_string) if request.query_string else ""
    raw_body = await request.read()
    out_body = raw_body
    mode = "raw"
    try:
        data = json.loads(raw_body.decode("utf-8"))
        if isinstance(data, dict) and "identifier" in data:
            norm_id, mode = normalize_identifier(data["identifier"])
            data["identifier"] = norm_id
            out_body = json.dumps(data).encode("utf-8")
    except Exception as e:
        log(f"POST /v3/get_headers{qs} JSON parse failed: {e}")

    session: aiohttp.ClientSession = request.app["client"]
    async with session.post(
        f"{UPSTREAM_HTTP}/v3/get_headers{qs}",
        data=out_body,
        headers={"Content-Type": "application/json"},
    ) as resp:
        resp_body = await resp.read()
        res_summary = "?"
        try:
            j = json.loads(resp_body.decode("utf-8"))
            res_summary = j.get("result", "?")
            if res_summary != "Headers":
                res_summary += f": {j.get('message', '')}"
        except Exception:
            pass
        log(f"POST /v3/get_headers{qs} ({mode}) -> HTTP {resp.status} {res_summary}")
        return web.Response(status=resp.status, body=resp_body, headers=filter_headers(resp.headers))


async def handle_http_proxy(request: web.Request):
    qs = ("?" + request.query_string) if request.query_string else ""
    url = f"{UPSTREAM_HTTP}{request.path}{qs}"
    body = await request.read() if request.can_read_body else None
    req_hdrs = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP and k.lower() != "host"}
    session: aiohttp.ClientSession = request.app["client"]
    async with session.request(request.method, url, data=body, headers=req_hdrs) as resp:
        resp_body = await resp.read()
        log(f"{request.method} {request.path}{qs} -> HTTP {resp.status}")
        return web.Response(status=resp.status, body=resp_body, headers=filter_headers(resp.headers))


async def on_startup(app: web.Application):
    app["client"] = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45))


async def on_cleanup(app: web.Application):
    await app["client"].close()


def main():
    app = web.Application(client_max_size=5 * 1024 * 1024)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    app.router.add_get("/v3/provisioning_session", handle_ws_provisioning)
    app.router.add_post("/v3/get_headers", handle_get_headers)
    app.router.add_route("*", "/{tail:.*}", handle_http_proxy)
    log(f"Starting SideStore-compat proxy on 0.0.0.0:{LISTEN_PORT} -> {UPSTREAM_HTTP}")
    web.run_app(app, host="0.0.0.0", port=LISTEN_PORT, access_log=None)


if __name__ == "__main__":
    main()
