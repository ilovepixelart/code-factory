"""Commit notifications for signed-in tabs. HTTP remains the source of snapshots."""

import asyncio
import hashlib
import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from code_factory.platform.db.listen import ListenConnection
from code_factory.platform.module import Resources
from code_factory.platform.web.guard import OWNER_COOKIE, SessionCheck
from code_factory.platform.web.middleware import host_allowed

UNAVAILABLE = '{"type":"unavailable"}'
READY = '{"type":"ready"}'


def _live_change(payload: str) -> str | None:
    try:
        event = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    if event.get("type") == "session" and isinstance(event.get("session"), str):
        return json.dumps({"type": "session", "session": event["session"]})
    if event.get("type") in ("question", "post"):
        repo, ticket = event.get("repository"), event.get("ticket")
        if isinstance(repo, str) and isinstance(ticket, str):
            return json.dumps({"type": event["type"], "repository": repo, "ticket": ticket})
    return None


def install_live(app: FastAPI, resources: Resources, check: SessionCheck, port: int) -> None:
    """Share a schema-scoped database listener among this process's sockets."""
    queues: set[asyncio.Queue[str]] = set()

    def broadcast(payload: str) -> None:
        for queue in queues:
            if queue.full() or payload in (READY, UNAVAILABLE):
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(READY if listening else UNAVAILABLE)
            else:
                queue.put_nowait(payload)

    listening = False

    def ready() -> None:
        nonlocal listening
        listening = True
        broadcast(READY)

    def disconnected() -> None:
        nonlocal listening
        listening = False
        broadcast(UNAVAILABLE)

    def changed(payload: str) -> None:
        if (message := _live_change(payload)) is not None:
            broadcast(message)

    schema = resources.settings.db_schema.encode()
    channel = "factory_live_" + hashlib.md5(schema, usedforsecurity=False).hexdigest()
    url = resources.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    listener = ListenConnection(url, channel, ready, changed, disconnected)

    @app.websocket("/api/live")
    async def live(socket: WebSocket) -> None:
        host = socket.headers.get("host", "")
        scheme = "https" if socket.url.scheme == "wss" else "http"
        cookie = socket.cookies.get(OWNER_COOKIE, "")
        if (
            not host_allowed(host, port)
            or socket.headers.get("origin") != f"{scheme}://{host}"
            or not cookie
            or not await check(cookie)
        ):
            await socket.close(code=1008)
            return
        if "team-live" not in resources.tasks.names:
            resources.tasks.start("team-live", listener.run)
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        queues.add(queue)
        if listening:
            queue.put_nowait(READY)
        try:
            await socket.accept()
            async with asyncio.TaskGroup() as tasks:
                receiver = tasks.create_task(socket.receive())
                sender = tasks.create_task(_stream(socket, queue, cookie, check))
                await asyncio.wait((receiver, sender), return_when=asyncio.FIRST_COMPLETED)
                receiver.cancel()
                sender.cancel()
        finally:
            queues.discard(queue)


async def _stream(
    socket: WebSocket, queue: asyncio.Queue[str], cookie: str, check: SessionCheck
) -> None:
    try:
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                message = '{"type":"heartbeat"}'
            if not await check(cookie):
                await socket.close(code=1008)
                return
            await socket.send_text(message)
    except WebSocketDisconnect:
        return
