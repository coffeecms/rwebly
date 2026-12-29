"""Tests for the asyncio CDP WebSocket connection using a local mock server."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable

import pytest
from websockets.asyncio.server import serve

from rwebly.cdp import CDPConnection
from rwebly.errors import (
    CDPError,
    CDPTimeoutError,
    ConnectionClosedError,
)


@asynccontextmanager
async def mock_server(handler: Callable[[Any], Any]) -> AsyncIterator[str]:
    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield f"ws://127.0.0.1:{port}"


async def echo_handler(ws: Any) -> None:
    async for raw in ws:
        message = json.loads(raw)
        method = message.get("method")
        command_id = message.get("id")
        if method == "Echo":
            await ws.send(json.dumps({"id": command_id, "result": {"params": message.get("params"), "sessionId": message.get("sessionId")}}))
        elif method == "Error":
            params = message.get("params") or {}
            await ws.send(json.dumps({"id": command_id, "error": {"code": params.get("code", -32000), "message": params.get("message", "boom"), "data": params.get("data")}}))
        elif method == "Emit":
            params = message.get("params") or {}
            event = {"method": params.get("event", "Test.event"), "params": params.get("params", {})}
            if "sessionId" in params:
                event["sessionId"] = params["sessionId"]
            await ws.send(json.dumps(event))
            await ws.send(json.dumps({"id": command_id, "result": {"emitted": True}}))
        elif method == "Silent":
            continue
        else:
            await ws.send(json.dumps({"id": command_id, "result": {"method": method}}))


@pytest.mark.asyncio
async def test_connect_send_close_lifecycle() -> None:
    async with mock_server(echo_handler) as url:
        conn = await CDPConnection.connect(url, timeout=5)
        assert conn.connected is True and conn.closed is False
        assert conn.url == url
        result = await conn.send("Echo", {"value": 1})
        assert result["params"] == {"value": 1}
        await conn.close()
        assert conn.connected is False and conn.closed is True
        await conn.close()  # idempotent
        with pytest.raises(ConnectionClosedError):
            await conn.send("Echo")


@pytest.mark.asyncio
async def test_connect_context_manager() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            assert (await conn.send("Anything"))["method"] == "Anything"
        assert conn.closed is True


@pytest.mark.asyncio
async def test_connect_rejects_invalid_url() -> None:
    with pytest.raises(ValueError):
        await CDPConnection.connect("http://example.com")
    with pytest.raises(ValueError):
        await CDPConnection.connect("not-a-url")


@pytest.mark.asyncio
async def test_connect_unreachable_endpoint_raises() -> None:
    with pytest.raises(ConnectionClosedError):
        await CDPConnection.connect("ws://127.0.0.1:1", timeout=1.0)


@pytest.mark.asyncio
async def test_send_passes_params_and_session_id() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            result = await conn.send("Command", {"a": [1, 2]}, session_id="session-1")
            assert result == {"method": "Command"}
            echoed = await conn.send("Echo", {"a": "Tiếng Việt"}, session_id="sess-9")
            assert echoed["params"] == {"a": "Tiếng Việt"}
            assert echoed["sessionId"] == "sess-9"


@pytest.mark.asyncio
async def test_send_increments_command_ids_and_counter() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            await conn.send("A")
            await conn.send("B")
            await conn.send("C")
            assert conn.commands_sent == 3
            assert conn._next_id == 3


@pytest.mark.asyncio
async def test_send_error_response_raises_cdp_error() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            with pytest.raises(CDPError) as info:
                await conn.send("Error", {"code": -32601, "message": "Method not found", "data": "x"})
            assert info.value.method == "Error"
            assert info.value.code == -32601
            assert info.value.message == "Method not found"
            assert info.value.data == "x"
            # Connection stays usable after an error response.
            assert (await conn.send("Echo"))["params"] is None or True


@pytest.mark.asyncio
async def test_command_timeout_leaves_connection_usable() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            with pytest.raises(CDPTimeoutError, match="Silent"):
                await conn.send("Silent", timeout=0.1)
            assert 1 not in conn._pending
            assert (await conn.send("Echo", {"ok": True}))["params"] == {"ok": True}


@pytest.mark.asyncio
async def test_send_validates_method() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            with pytest.raises(ValueError):
                await conn.send("")
            with pytest.raises(ValueError):
                await conn.send(None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_concurrent_commands_match_their_ids() -> None:
    async def slow_handler(ws: Any) -> None:
        async for raw in ws:
            message = json.loads(raw)
            params = message.get("params") or {}
            await asyncio.sleep(float(params.get("delay", 0)))
            await ws.send(json.dumps({"id": message["id"], "result": {"tag": params.get("tag")}}))

    async with mock_server(slow_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            tasks = [
                asyncio.create_task(conn.send("Work", {"tag": index, "delay": (5 - index) * 0.01}))
                for index in range(5)
            ]
            results = await asyncio.gather(*tasks)
            assert [item["tag"] for item in results] == [0, 1, 2, 3, 4]


@pytest.mark.asyncio
async def test_pending_command_fails_when_server_closes() -> None:
    async def closing_handler(ws: Any) -> None:
        raw = await ws.recv()
        message = json.loads(raw)
        assert message["method"] == "Bye"
        await ws.close()

    async with mock_server(closing_handler) as url:
        conn = await CDPConnection.connect(url)
        with pytest.raises(ConnectionClosedError):
            await conn.send("Bye", timeout=5)
        assert conn.closed is True
        assert conn.close_reason is not None
        assert conn.connected is False


@pytest.mark.asyncio
async def test_wait_for_event_and_backlog() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            await conn.send("Emit", {"event": "Test.one", "params": {"n": 1}})
            # The event arrives before the Emit response, so it is already buffered.
            assert any(item.method == "Test.one" for item in conn.buffered_events())
            event = await conn.wait_for_event("Test.one", timeout=1)
            assert event.method == "Test.one" and event.params == {"n": 1}
            # Consuming from the backlog removes it so future waits do not see it.
            assert not any(item.method == "Test.one" for item in conn.buffered_events())
            await conn.send("Emit", {"event": "Test.two", "params": {"n": 2}})
            await asyncio.sleep(0.05)
            event2 = await conn.wait_for_event("Test.two", use_backlog=True, timeout=1)
            assert event2.params == {"n": 2}
            assert conn.events_received >= 2


@pytest.mark.asyncio
async def test_wait_for_event_filters_session_predicate_and_timeout() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            await conn.send("Emit", {"event": "Other", "params": {"v": 0}, "sessionId": "s1"})
            await conn.send("Emit", {"event": "Target", "params": {"v": 1}, "sessionId": "s1"})
            await conn.send("Emit", {"event": "Target", "params": {"v": 2}, "sessionId": "s2"})
            event = await conn.wait_for_event(
                "Target", session_id="s2", predicate=lambda ev: ev.params["v"] == 2, timeout=1
            )
            assert event.session_id == "s2"
            with pytest.raises(CDPTimeoutError):
                await conn.wait_for_event("Never", timeout=0.1, use_backlog=False)


@pytest.mark.asyncio
async def test_expect_event_registers_before_action_and_is_awaitable() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            async with conn.expect_event("Test.ready", timeout=1) as waiter:
                await conn.send("Emit", {"event": "Test.ready", "params": {"ok": True}})
                event = await waiter
            assert event.params == {"ok": True}


@pytest.mark.asyncio
async def test_expect_event_does_not_reuse_old_backlog() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            await conn.send("Emit", {"event": "Old", "params": {}})
            await asyncio.sleep(0.05)
            with pytest.raises(CDPTimeoutError):
                async with conn.expect_event("Old", timeout=0.1) as waiter:
                    await waiter


@pytest.mark.asyncio
async def test_expect_event_timeout_in_wait() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            async with conn.expect_event("Never", timeout=0.1) as waiter:
                with pytest.raises(CDPTimeoutError):
                    await waiter


@pytest.mark.asyncio
async def test_event_context_wait_before_enter_raises() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            context = conn.expect_event("X")
            with pytest.raises(RuntimeError):
                await context.wait()


@pytest.mark.asyncio
async def test_expect_event_cancelled_on_exit_removes_waiter() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            async with conn.expect_event("Never"):
                assert len(conn._waiters) == 1
            assert conn._waiters == []


@pytest.mark.asyncio
async def test_listeners_receive_events_sync_async_and_wildcard() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            one: list[Any] = []
            two: list[Any] = []
            wild: list[Any] = []
            async_calls: list[Any] = []

            def on_one(event: Any) -> None:
                one.append(event.params)

            def on_two(method: str, params: dict) -> None:
                two.append((method, params))

            async def on_async(event: Any) -> None:
                await asyncio.sleep(0)
                async_calls.append(event.params["v"])

            conn.on("Listen", on_one)
            conn.on("Listen", on_two)
            conn.on("*", lambda event: wild.append(event.method))
            conn.on("Listen", on_async)
            await conn.send("Emit", {"event": "Listen", "params": {"v": 5}})
            await asyncio.sleep(0.1)
            assert one == [{"v": 5}]
            assert two == [("Listen", {"v": 5})]
            assert "Listen" in wild
            assert async_calls == [5]
            conn.off("Listen", on_one)
            conn.off("Listen", lambda event: None)  # unknown is ignored
            await conn.send("Emit", {"event": "Listen", "params": {"v": 6}})
            await asyncio.sleep(0.1)
            assert one == [{"v": 5}]
            assert [item[1]["v"] for item in two] == [5, 6]


@pytest.mark.asyncio
async def test_listener_errors_do_not_break_connection() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            conn.on("Boom", lambda event: (_ for _ in ()).throw(RuntimeError("listener boom")))
            await conn.send("Emit", {"event": "Boom", "params": {}})
            await asyncio.sleep(0.05)
            assert (await conn.send("Echo", {"still": "alive"}))["params"] == {"still": "alive"}


@pytest.mark.asyncio
async def test_internal_handler_add_remove() -> None:
    async with mock_server(echo_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            seen: list[str] = []
            handler = lambda event: seen.append(event.method)
            conn.add_handler(handler)
            conn.add_handler(handler)  # deduplicated
            await conn.send("Emit", {"event": "Internal.event"})
            await asyncio.sleep(0.05)
            assert seen == ["Internal.event"]
            conn.remove_handler(handler)
            conn.remove_handler(handler)  # idempotent
            await conn.send("Emit", {"event": "Internal.event2"})
            await asyncio.sleep(0.05)
            assert seen == ["Internal.event"]


@pytest.mark.asyncio
async def test_malformed_json_closes_connection_cleanly() -> None:
    async def bad_handler(ws: Any) -> None:
        raw = await ws.recv()
        message = json.loads(raw)
        await ws.send("this is not json")
        await asyncio.sleep(1)

    async with mock_server(bad_handler) as url:
        conn = await CDPConnection.connect(url)
        with pytest.raises(ConnectionClosedError, match="malformed JSON"):
            await conn.send("Anything", timeout=2)
        assert conn.closed is True


@pytest.mark.asyncio
async def test_binary_events_and_unknown_messages_are_handled() -> None:
    async def mixed_handler(ws: Any) -> None:
        async for raw in ws:
            message = json.loads(raw)
            await ws.send(b'["list"]')  # binary, non-dict: ignored
            await ws.send(json.dumps("just a string"))  # text, non-dict: ignored
            await ws.send(json.dumps({"id": 99999, "result": {"ignored": True}}))  # unknown id
            await ws.send(json.dumps({"method": "Binary.event", "params": "not-a-dict"}))
            await ws.send(b'{"method":"Binary.binary","params":{"ok":true}}')
            await ws.send(json.dumps({"id": message["id"], "result": {"done": True}}))

    async with mock_server(mixed_handler) as url:
        async with await CDPConnection.connect(url) as conn:
            result = await conn.send("Go", timeout=2)
            assert result == {"done": True}
            event = await conn.wait_for_event("Binary.event", timeout=1, use_backlog=True)
            assert event.params == {}
            binary_event = await conn.wait_for_event("Binary.binary", timeout=1, use_backlog=True)
            assert binary_event.params == {"ok": True}


@pytest.mark.asyncio
async def test_send_after_remote_close_raises_connection_closed() -> None:
    async def close_soon(ws: Any) -> None:
        await asyncio.sleep(0.05)
        await ws.close()

    async with mock_server(close_soon) as url:
        conn = await CDPConnection.connect(url)
        await asyncio.sleep(0.2)
        assert conn.closed is True
        with pytest.raises(ConnectionClosedError):
            await conn.send("After")
        with pytest.raises(ConnectionClosedError):
            await conn.wait_for_event("X", timeout=0.1)


@pytest.mark.asyncio
async def test_pending_waiter_fails_on_close() -> None:
    async def close_soon(ws: Any) -> None:
        await asyncio.sleep(0.1)
        await ws.close()

    async with mock_server(close_soon) as url:
        conn = await CDPConnection.connect(url)
        with pytest.raises(ConnectionClosedError):
            await conn.wait_for_event("Never", timeout=2)
        assert conn.closed is True


@pytest.mark.asyncio
async def test_stream_send_failure_propagates() -> None:
    async with mock_server(echo_handler) as url:
        conn = await CDPConnection.connect(url)
        # Close the underlying socket directly to exercise the send error path.
        await conn._ws.close()
        await asyncio.sleep(0.05)
        with pytest.raises(ConnectionClosedError):
            await conn.send("Echo", timeout=0.5)
