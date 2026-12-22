"""Commit notifications for signed-in tabs. HTTP remains the source of snapshots."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from functools import partial

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from code_factory.platform.db.listen import ListenConnection
from code_factory.platform.module import LiveWatch, Resources
from code_factory.platform.web.guard import SessionCheck, owner_cookie
from code_factory.platform.web.middleware import host_allowed

MAX_USAGE_IDS = 4096
MAX_SESSION_ID = 1024
WATCH_RETRY_S = 5.0
MAX_WATCH_RETRY_S = 60.0
logger = logging.getLogger(__name__)

UNAVAILABLE = '{"type":"unavailable"}'
READY = '{"type":"ready"}'


def _live_change(payload: str) -> str | None:
    try:
        event = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    if event.get("type") == "views":
        return _view_change(event)
    if event.get("type") == "session" and isinstance(event.get("session"), str):
        return json.dumps({"type": "session", "session": event["session"]})
    if event.get("type") in ("question", "post"):
        repo, ticket = event.get("repository"), event.get("ticket")
        if isinstance(repo, str) and isinstance(ticket, str):
            return json.dumps({"type": event["type"], "repository": repo, "ticket": ticket})
    return None


def _view_change(event: dict[str, object]) -> str | None:
    if event.get("group") not in (
        "tickets",
        "archive",
        "work",
        "checks",
        "repositories",
        "agents",
        "attention",
        "memory",
        "flow",
        "factory",
        "scorers",
        "benchmarks",
        "improvements",
    ):
        return None
    result = {"type": "views", "group": event["group"]}
    if isinstance(event.get("ticket"), str):
        result["ticket"] = event["ticket"]
        if event["group"] == "tickets" and isinstance(event.get("preview_repository"), str):
            result["preview_repository"] = event["preview_repository"]
    if event["group"] == "memory" and isinstance(event.get("repository"), str):
        result["repository"] = event["repository"]
    return json.dumps(result)


def _worker_changed(name: str, broadcast: Callable[[str], None]) -> None:
    if name in ("follower", "delivery-pass", "delivery-intake"):
        broadcast('{"type":"views","group":"workers"}')


def _enqueue(queue: asyncio.Queue[str], payload: str, listening: bool) -> None:
    if queue.full() or payload in (READY, UNAVAILABLE):
        while not queue.empty():
            queue.get_nowait()
        payload = READY if listening else UNAVAILABLE
    queue.put_nowait(payload)


async def _owner_cookie(socket: WebSocket, port: int, check: SessionCheck) -> str:
    host = socket.headers.get("host", "")
    scheme = "https" if socket.url.scheme == "wss" else "http"
    cookie = socket.cookies.get(owner_cookie(socket.scope), "")
    if (
        not host_allowed(host, port)
        or socket.headers.get("origin") != f"{scheme}://{host}"
        or not cookie
        or not await check(cookie)
    ):
        return ""
    return cookie


def install_live(app: FastAPI, resources: Resources, check: SessionCheck, port: int) -> None:
    """Share a schema-scoped database listener among this process's sockets."""
    queues: set[asyncio.Queue[str]] = set()

    def enqueue(queue: asyncio.Queue[str], payload: str) -> None:
        _enqueue(queue, payload, listening)

    def broadcast(payload: str) -> None:
        for queue in queues:
            enqueue(queue, payload)

    for group, bind in resources.live_sources.items():
        bind(partial(broadcast, json.dumps({"type": "views", "group": group})))

    resources.tasks.on_status = lambda name: _worker_changed(name, broadcast)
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
        cookie = await _owner_cookie(socket, port, check)
        if not cookie:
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
                receiver = tasks.create_task(
                    _subscriptions(
                        socket, resources, partial(enqueue, queue), lambda: check(cookie)
                    )
                )
                sender = tasks.create_task(_stream(socket, queue, cookie, check))
                await asyncio.wait((receiver, sender), return_when=asyncio.FIRST_COMPLETED)
                receiver.cancel()
                sender.cancel()
        finally:
            queues.discard(queue)


def _subscription(message: object) -> tuple[str, tuple[str, ...]]:
    if not isinstance(message, dict):
        raise TypeError("Expected a subscription object")
    topic = message.get("type")
    ids = message.get("sessions", [])
    if (
        not isinstance(topic, str)
        or topic not in ("config", "usage")
        or not isinstance(ids, list)
        or len(ids) > MAX_USAGE_IDS
    ):
        raise ValueError("Invalid subscription")
    sessions: list[str] = []
    for session_id in ids:
        if not isinstance(session_id, str) or len(session_id) > MAX_SESSION_ID:
            raise ValueError("Invalid session ID")
        sessions.append(session_id)
    return topic, tuple(sessions)


async def _watch(
    topic: str,
    observe: LiveWatch,
    ids: tuple[str, ...],
    changed: Callable[[], None],
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    """Keep other topics live and request a snapshot while a file watch is unavailable."""
    delay = WATCH_RETRY_S
    failed = False
    while True:
        try:
            if failed and not await authorized():
                return
            await observe(ids, changed)
        except Exception as error:  # noqa: BLE001  # a failed source must not end the socket
            if not failed:
                # A filesystem error can contain private paths or session IDs.
                logger.warning("Live %s watch failed (%s). Retrying.", topic, type(error).__name__)
                failed = True
            changed()
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_WATCH_RETRY_S)
        else:
            return


async def _subscriptions(
    socket: WebSocket,
    resources: Resources,
    notify: Callable[[str], None],
    authorized: Callable[[], Awaitable[bool]],
) -> None:
    watchers: dict[str, asyncio.Task[None]] = {}
    try:
        while True:
            message = await socket.receive_json()
            if not await authorized():
                await socket.close(code=1008)
                return
            topic, ids = _subscription(message)
            if (watcher := watchers.pop(topic, None)) is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            observe = resources.live_watches.get(topic)
            if observe and (ids or topic == "config"):
                frame = json.dumps({"type": topic})
                watchers[topic] = asyncio.create_task(
                    _watch(topic, observe, ids, partial(notify, frame), authorized)
                )
    except WebSocketDisconnect:
        return
    except TypeError, ValueError:
        await socket.close(code=1008)
    finally:
        for watcher in watchers.values():
            watcher.cancel()
        await asyncio.gather(*watchers.values(), return_exceptions=True)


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
