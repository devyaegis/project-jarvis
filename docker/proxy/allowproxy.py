#!/usr/bin/env python3
"""Allowlist-only HTTPS proxy: the only way Jarvis' containers can reach the internet.

Containers send HTTPS through this proxy (HTTPS_PROXY=http://proxy:3128). It opens a
tunnel only when the site is in the allowlist, and refuses everything else. Plain HTTP
is refused too. The allowlist is re-read on every request, so edits apply immediately.
Every decision is logged: docker logs jarvis-proxy

It also forwards OLLAMA_FORWARD (e.g. ollama:11434) on OLLAMA_PORT, so apps on the PC (Gisa, Isip, Sulat) can
share Jarvis' model without the model container itself joining a network that reaches the internet. compose.yaml
publishes that port on 127.0.0.1 only.
"""
import asyncio
import os
import sys
from datetime import datetime

ALLOWLIST = os.environ.get("ALLOWLIST", "/etc/jarvis/allowlist.txt")
PORT = int(os.environ.get("PORT", "3128"))
ALLOWED_PORTS = {443}
OLLAMA_FORWARD = os.environ.get("OLLAMA_FORWARD", "")   # host:port of the model server, "" = off
OLLAMA_PORT = int(os.environ.get("OLLAMA_PORT", "11434"))


def log(verdict, host, extra=""):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {verdict:<5} {host} {extra}".rstrip(), flush=True)


def load_allowlist():
    try:
        with open(ALLOWLIST, encoding="utf-8") as f:
            return [l.split("#", 1)[0].strip().lower().lstrip(".") for l in f if l.split("#", 1)[0].strip()]
    except OSError as e:
        log("ERROR", "-", f"can't read allowlist: {e}")
        return []


def allowed(host):
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in load_allowlist())


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def reply(writer, status, text):
    body = (text + "\n").encode()
    writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)
    await writer.drain()
    writer.close()


async def handle(reader, writer):
    try:
        first = await asyncio.wait_for(reader.readline(), 30)
        while True:  # skip the request headers
            line = await asyncio.wait_for(reader.readline(), 30)
            if line in (b"\r\n", b"\n", b""):
                break
        parts = first.decode("latin-1").split()
        if len(parts) < 2:
            return writer.close()
        method, target = parts[0].upper(), parts[1]
        if method != "CONNECT":
            log("DENY", target[:80], "(plain HTTP is not allowed)")
            return await reply(writer, "403 Forbidden", "Jarvis proxy: only HTTPS to allowlisted sites")
        host, _, port = target.rpartition(":")
        host = host.strip("[]")
        if not port.isdigit() or int(port) not in ALLOWED_PORTS or not allowed(host):
            log("DENY", target)
            return await reply(writer, "403 Forbidden", f"Jarvis proxy: {host} is not in the allowlist")
        try:
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 15)
        except (OSError, asyncio.TimeoutError) as e:
            log("FAIL", target, f"({e.__class__.__name__})")
            return await reply(writer, "502 Bad Gateway", f"Jarvis proxy: couldn't reach {host}")
        log("ALLOW", target)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))
    except (asyncio.TimeoutError, ConnectionError, OSError):
        try:
            writer.close()
        except OSError:
            pass


async def forward(reader, writer):
    """Plain TCP relay to the model server (not the internet: it lives on the internal network)."""
    host, _, port = OLLAMA_FORWARD.rpartition(":")
    try:
        up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 10)
    except (OSError, asyncio.TimeoutError, ValueError):
        writer.close()   # model is off (jarvis off): the app sees a refused connection
        return
    await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))


async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", PORT)
    log("START", f"listening on :{PORT}", f"allowlist {ALLOWLIST}: {', '.join(load_allowlist()) or '(empty)'}")
    servers = [server]
    if OLLAMA_FORWARD:
        servers.append(await asyncio.start_server(forward, "0.0.0.0", OLLAMA_PORT))
        log("START", f"forwarding :{OLLAMA_PORT} to {OLLAMA_FORWARD}")
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
