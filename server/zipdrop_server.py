#!/usr/bin/env python3
"""ZipDrop server.

Serves the ZipDrop page, coordinates WebRTC rooms (signaling over a
WebSocket), and relays files store-and-forward when a direct peer
connection can't be established. The relay streams to disk in parts,
so there is no app-level file size limit.

Env:
  ZD_PORT  listen port (default 8465)
  ZD_DATA  data dir for relay temp files + logs (default ../data)
"""
import asyncio
import json
import os
import time

from aiohttp import web

PORT = int(os.environ.get("ZD_PORT", "8465"))
BASE = os.path.dirname(os.path.abspath(__file__))
WEB_ROOT = os.path.join(BASE, "..")
DATA = os.environ.get("ZD_DATA", os.path.join(BASE, "..", "data"))
RELAY_DIR = os.path.join(DATA, "relay")
ROOM_TTL = 15 * 60  # idle rooms (no live host) are dropped after this

os.makedirs(RELAY_DIR, exist_ok=True)

rooms = {}  # code -> Room


def now():
    return time.time()


class Room:
    def __init__(self, code):
        self.code = code
        self.host = None
        self.guest = None
        self.touched = now()
        self.relay_path = os.path.join(RELAY_DIR, code + ".bin")
        self.relay_parts = 0
        self.relay_size = 0
        self.relay_meta = None
        self.relay_ready = False

    def touch(self):
        self.touched = now()


async def send(ws, obj):
    if ws is not None and not ws.closed:
        try:
            await ws.send_json(obj)
        except Exception:
            pass


def drop_room(code):
    room = rooms.pop(code, None)
    if room is not None:
        try:
            if os.path.exists(room.relay_path):
                os.remove(room.relay_path)
        except OSError:
            pass


@web.middleware
async def cors_middleware(request, handler):
    """Allow the GitHub Pages copy of the page to use this server too.
    ZipDrop's security model is the 3-letter code, so any origin may call."""
    if request.method == "OPTIONS":
        resp = web.Response()
    else:
        try:
            resp = await handler(request)
        except web.HTTPException as e:
            resp = e
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Max-Age"] = "86400"
    return resp


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    role = None
    room = None
    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except Exception:
                continue
            t = data.get("type")

            if t == "host":
                code = (data.get("code") or "").upper()
                if not code:
                    continue
                existing = rooms.get(code)
                if (
                    existing is not None
                    and existing.host is not None
                    and not existing.host.closed
                    and existing.host is not ws
                ):
                    await send(ws, {"type": "code-taken"})
                    continue
                room = existing or Room(code)
                rooms[code] = room
                room.host = ws
                role = "host"
                room.touch()
                await send(ws, {"type": "hosted", "code": code})
                if room.guest is not None and not room.guest.closed:
                    await send(ws, {"type": "guest-joined"})

            elif t == "join":
                code = (data.get("code") or "").upper()
                target = rooms.get(code)
                if (
                    target is None
                    or target.host is None
                    or target.host.closed
                ):
                    await send(ws, {"type": "no-room"})
                    continue
                room = target
                room.guest = ws
                role = "guest"
                room.touch()
                await send(ws, {"type": "joined", "code": code})
                await send(room.host, {"type": "guest-joined"})
                if room.relay_ready and room.relay_meta:
                    await send(ws, {"type": "relay-ready", **room.relay_meta})

            elif t == "signal":
                if room is None:
                    continue
                room.touch()
                target = room.guest if role == "host" else room.host
                await send(
                    target, {"type": "signal", "payload": data.get("payload")}
                )

            elif t == "relay-request":
                if room is None:
                    continue
                room.touch()
                await send(room.host, {"type": "relay-request"})

    finally:
        if room is not None:
            if role == "host" and room.host is ws:
                room.host = None
                await send(room.guest, {"type": "host-left"})
                drop_room(room.code)
            elif role == "guest" and room.guest is ws:
                room.guest = None
                await send(room.host, {"type": "guest-left"})
    return ws


async def relay_part(request):
    code = request.match_info["code"].upper()
    n = int(request.match_info["n"])
    room = rooms.get(code)
    if room is None:
        return web.Response(status=404, text="no room")
    if n != room.relay_parts:
        return web.Response(
            status=409, text=f"expected part {room.relay_parts}"
        )
    body = await request.read()
    mode = "ab" if n > 0 else "wb"
    with open(room.relay_path, mode) as f:
        f.write(body)
    room.relay_parts += 1
    room.relay_size += len(body)
    room.touch()
    return web.json_response({"ok": True, "received": room.relay_size})


async def relay_complete(request):
    code = request.match_info["code"].upper()
    room = rooms.get(code)
    if room is None:
        return web.Response(status=404, text="no room")
    meta = await request.json()
    size = int(meta.get("size", 0))
    if size != room.relay_size:
        return web.Response(
            status=400,
            text=f"size mismatch: got {room.relay_size}, expected {size}",
        )
    room.relay_meta = {
        "filename": meta.get("filename") or "downloaded_file",
        "filetype": meta.get("filetype") or "application/octet-stream",
        "size": size,
    }
    room.relay_ready = True
    room.touch()
    await send(room.guest, {"type": "relay-ready", **room.relay_meta})
    return web.json_response({"ok": True})


async def relay_file(request):
    code = request.match_info["code"].upper()
    room = rooms.get(code)
    if (
        room is None
        or not room.relay_ready
        or room.relay_meta is None
        or not os.path.exists(room.relay_path)
    ):
        return web.Response(status=404, text="no relay file")
    size = os.path.getsize(room.relay_path)
    resp = web.StreamResponse(
        headers={
            "Content-Type": room.relay_meta["filetype"],
            "Content-Length": str(size),
            "Access-Control-Allow-Origin": "*",
        }
    )
    await resp.prepare(request)
    complete = False
    try:
        with open(room.relay_path, "rb") as f:
            while True:
                chunk = f.read(256 * 1024)
                if not chunk:
                    break
                await resp.write(chunk)
        complete = True
    except (ConnectionResetError, asyncio.CancelledError):
        complete = False
    try:
        await resp.write_eof()
    except Exception:
        pass
    if complete:
        room.relay_ready = False
        room.relay_parts = 0
        room.relay_size = 0
        try:
            os.remove(room.relay_path)
        except OSError:
            pass
    return resp


async def index(_request):
    return web.FileResponse(os.path.join(WEB_ROOT, "index.html"))


async def icon(_request):
    return web.FileResponse(os.path.join(WEB_ROOT, "apple-touch-icon.png"))


async def health(_request):
    return web.json_response({"ok": True, "rooms": len(rooms)})


async def cleanup_loop():
    while True:
        await asyncio.sleep(60)
        t = now()
        for code in list(rooms.keys()):
            room = rooms[code]
            host_gone = room.host is None or room.host.closed
            if host_gone and t - room.touched > ROOM_TTL:
                drop_room(code)
            elif t - room.touched > ROOM_TTL * 4:
                drop_room(code)


async def on_startup(app):
    app["cleanup"] = asyncio.ensure_future(cleanup_loop())


async def on_cleanup(app):
    app["cleanup"].cancel()


def main():
    app = web.Application(
        client_max_size=1024 * 1024 * 1024, middlewares=[cors_middleware]
    )
    app.router.add_get("/", index)
    app.router.add_get("/apple-touch-icon.png", icon)
    app.router.add_get("/api/health", health)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/relay/{code}/part/{n}", relay_part)
    app.router.add_post("/relay/{code}/complete", relay_complete)
    app.router.add_get("/relay/{code}/file", relay_file)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)


if __name__ == "__main__":
    main()
