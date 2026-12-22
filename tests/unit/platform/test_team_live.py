"""Delivery boundaries shared by signed-in tabs in one server process."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI, WebSocketDisconnect
from starlette.testclient import TestClient, WebSocketTestSession

from code_factory.app import build_resources, build_services
from code_factory.platform.config import Settings
from code_factory.platform.web import live
from code_factory.runs.models import StartupEvent
from code_factory.runs.service import RunService

ORIGIN = "http://127.0.0.1:4000"
EVENT = '{"type":"question","repository":"sample","ticket":"CF-1"}'


def _check_startup_burst(
    client: TestClient, runs: RunService, first: WebSocketTestSession, second: WebSocketTestSession
) -> None:
    def hold_tickets() -> None:
        for number in range(101):
            runs.record_startup(
                StartupEvent(
                    at=datetime.now(UTC),
                    ticket=f"CF-{number}",
                    repository="sample",
                    stage="spec",
                    source="Queue",
                    reason="Private detail",
                )
            )

    assert client.portal is not None
    client.portal.call(hold_tickets)
    assert (
        first.receive_json() == second.receive_json() == {"type": "views", "group": "startup-log"}
    )
    assert len(runs.startup_log) == 100
    assert runs.startup_log[0].ticket == "CF-100"


def test_overflow_resyncs_tabs_and_revocation_closes_them(
    monkeypatch: pytest.MonkeyPatch, offline_settings: Settings
) -> None:
    resources = build_resources(offline_settings)
    runs = build_services(resources).get(RunService)
    allowed = True
    deliver = Mock()
    lose_listener = Mock()
    restore_listener = Mock()

    def listener(
        _dsn: str,
        _channel: str,
        ready: Callable[[], None],
        publish: Callable[[str], None],
        _lost: Callable[[], None],
    ) -> Mock:
        deliver.side_effect = publish
        lose_listener.side_effect = _lost
        restore_listener.side_effect = ready

        async def run() -> None:
            ready()
            await asyncio.Event().wait()

        return Mock(run=run)

    async def check(cookie: str) -> bool:
        return allowed and cookie == "session"

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with resources.tasks.run():
            yield

    monkeypatch.setattr(live, "ListenConnection", listener)
    app = FastAPI(lifespan=lifespan)
    live.install_live(app, resources, check, 4000)

    def burst() -> None:
        for _ in range(33):
            deliver(EVENT)

    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set("code_factory_owner", "session")
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "ws://127.0.0.1:4000/api/live", headers={"origin": "http://other"}
            ),
        ):
            pytest.fail("unexpected socket acceptance")
        with client.websocket_connect(
            "ws://127.0.0.1:4000/api/live", headers={"origin": ORIGIN}
        ) as first:
            assert first.receive_json() == {"type": "ready"}
            with client.websocket_connect(
                "ws://127.0.0.1:4000/api/live", headers={"origin": ORIGIN}
            ) as second:
                assert second.receive_json() == {"type": "ready"}
                assert client.portal is not None
                _check_startup_burst(client, runs, first, second)
                client.portal.call(lose_listener)
                assert first.receive_json() == second.receive_json() == {"type": "unavailable"}
                with client.websocket_connect(
                    "ws://127.0.0.1:4000/api/live", headers={"origin": ORIGIN}
                ) as late:
                    client.portal.call(restore_listener)
                    assert late.receive_json() == {"type": "ready"}
                    client.portal.call(deliver, EVENT)
                    assert late.receive_json() == json.loads(EVENT)
                assert first.receive_json() == second.receive_json() == {"type": "ready"}
                assert first.receive_json() == second.receive_json() == json.loads(EVENT)
                client.portal.call(burst)
                assert first.receive_json() == second.receive_json() == {"type": "ready"}
                client.portal.call(deliver, EVENT)
                assert first.receive_json() == second.receive_json() == json.loads(EVENT)
                allowed = False
                client.portal.call(deliver, EVENT)
                with pytest.raises(WebSocketDisconnect) as closed:
                    first.receive_text()
                assert closed.value.code == 1008


@pytest.mark.parametrize("payload", ["invalid", "{}", '{"type":"question","ticket":1}'])
def test_unrecognized_notifications_are_ignored(payload: str) -> None:
    assert live._live_change(payload) is None


def test_scoped_changes_expose_only_the_group_and_ticket() -> None:
    event = {"type": "views", "group": "work", "ticket": "CF-1"}
    assert json.loads(live._live_change(json.dumps(event | {"other": True})) or "null") == event
    assert live._live_change('{"type":"views","group":"unknown"}') is None


def test_preview_changes_include_only_the_preview_owner() -> None:
    event = {"type": "views", "group": "tickets", "ticket": "CF-1", "preview_repository": "demo"}
    assert json.loads(live._live_change(json.dumps(event | {"port": 6000})) or "null") == event


async def test_usage_subscription_is_replaced_and_closed_on_invalid_input(
    offline_settings: Settings,
) -> None:
    resources = build_resources(offline_settings)
    ended = asyncio.Event()
    watching = asyncio.Event()
    messages = iter([{"type": "usage", "sessions": ["one"]}, {"type": "usage"}, {"type": "bad"}])

    async def observe(ids: tuple[str, ...], changed: Callable[[], None]) -> None:
        assert ids == ("one",)
        changed()
        watching.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.set()

    async def receive() -> object:
        message = next(messages)
        if "sessions" not in message:
            await asyncio.wait_for(watching.wait(), 2)
        return message

    socket = Mock()
    socket.receive_json = receive
    socket.close = AsyncMock()
    resources.live_watches["usage"] = observe
    notify = Mock()
    await live._subscriptions(socket, resources, notify, AsyncMock(return_value=True))
    assert ended.is_set()
    notify.assert_called_once_with('{"type": "usage"}')
    socket.close.assert_awaited_once_with(code=1008)


@pytest.mark.parametrize("allowed", [True, False])
async def test_failed_watch_logs_no_private_detail_and_rechecks_access_before_retry(
    offline_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    allowed: bool,
) -> None:
    resources = build_resources(offline_settings)
    monkeypatch.setattr(live, "WATCH_RETRY_S", 0.001)
    settled = asyncio.Event()
    calls = 0
    checks = 0

    async def authorized() -> bool:
        nonlocal checks
        checks += 1
        if checks == 1 or allowed:
            return True
        settled.set()
        return False

    async def observe(ids: tuple[str, ...], changed: Callable[[], None]) -> None:
        nonlocal calls
        assert ids == ("private-session",)
        calls += 1
        if calls < 3:
            raise OSError("private-path")
        changed()
        settled.set()
        await asyncio.Event().wait()

    async def receive() -> object:
        if not checks:
            return {"type": "usage", "sessions": ["private-session"]}
        await asyncio.wait_for(settled.wait(), 1)
        raise WebSocketDisconnect

    socket = Mock()
    socket.receive_json = receive
    resources.live_watches["usage"] = observe
    notify = Mock()
    await live._subscriptions(socket, resources, notify, authorized)
    assert calls == (3 if allowed else 1)
    assert checks == (3 if allowed else 2)
    assert caplog.text.count("usage watch failed") == 1
    assert "private-" not in caplog.text
    assert [call.args[0] for call in notify.call_args_list] == ['{"type": "usage"}'] * calls
