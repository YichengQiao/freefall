"""Windows control channel: loopback TCP port + per-run token.

The token server and the endpoint reader are plain asyncio TCP, so they are
tested on every platform; the end-to-end serve test runs only on Windows.
"""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager

import pytest

from freefall import server
from freefall.config import Config
from freefall.mcp import Bridge


@pytest.mark.parametrize("cancel", [False, True], ids=["unlink-error", "cancel-during-unlink"])
def test_control_listener_closes_even_if_endpoint_removal_is_interrupted(cancel):
    import threading
    from unittest.mock import AsyncMock, Mock

    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def unlink(*, missing_ok):
            assert missing_ok
            if not cancel:
                raise PermissionError
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=5)

        listener = Mock()
        listener.wait_closed = AsyncMock()
        path = Mock()
        path.unlink.side_effect = unlink

        async def serve():
            async with server._WindowsControl(listener, path):
                pass

        task = asyncio.create_task(serve())
        try:
            if cancel:
                await asyncio.wait_for(started.wait(), timeout=2)
                task.cancel()
            with pytest.raises(asyncio.CancelledError if cancel else PermissionError):
                await asyncio.wait_for(task, timeout=2)
            listener.close.assert_called_once_with()
            listener.wait_closed.assert_awaited_once_with()
        finally:
            release.set()

    asyncio.run(run())


async def ask(port, payload):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write((json.dumps(payload) + "\n").encode())
        await writer.drain()
        return json.loads(await reader.readline())
    finally:
        writer.close()


@pytest.mark.parametrize("cancellations", [1, 2])
@pytest.mark.parametrize("fail", [False, True], ids=["publish", "write-error"])
def test_cancel_during_control_startup_waits_for_the_writer(tmp_path, monkeypatch, fail, cancellations):
    import threading

    path = tmp_path / "control.json"
    path.write_text("previous", encoding="utf-8")
    replace = server.os.replace

    async def run():
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()

        def delayed_replace(src, dst):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(timeout=5)
            if fail:
                raise PermissionError
            replace(src, dst)

        monkeypatch.setattr(server.os, "replace", delayed_replace)
        task = asyncio.create_task(server._start_windows_control(server.Hub(Config()), path))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            for _ in range(cancellations):
                task.cancel()
                await asyncio.sleep(0)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())  # Drains the executor, including a detached writer.
    if fail:
        assert path.read_text(encoding="utf-8") == "previous"
    else:
        assert not path.exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_control_port_needs_the_run_token_and_removes_its_endpoint(tmp_path, monkeypatch):
    offloaded = []
    real_to_thread = asyncio.to_thread

    async def tracking_to_thread(func, /, *args, **kwargs):
        offloaded.append(func)
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", tracking_to_thread)

    async def run():
        path = tmp_path / "control-1.json"
        control = await server._start_windows_control(server.Hub(Config()), path)
        async with control:
            endpoint = json.loads(path.read_text(encoding="utf-8"))
            assert set(endpoint) == {"port", "token"} and len(endpoint["token"]) == 64
            port = endpoint["port"]
            assert await ask(port, {"op": "tasks"}) == {"error": "unauthorized"}
            assert await ask(port, {"op": "tasks", "token": "wrong"}) == {"error": "unauthorized"}
            assert await ask(port, {"op": "tasks", "token": endpoint["token"]}) == {"offline": True}
        assert not path.exists()

    asyncio.run(run())
    # Endpoint write and removal stay off the event loop (#1955).
    assert len(offloaded) == 2


def test_bridge_reads_the_endpoint_or_falls_back(tmp_path):
    async def run():
        async def handler(reader, writer):
            writer.close()

        listener = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        good = tmp_path / "good.json"
        good.write_text(json.dumps({"port": port, "token": "tok-123"}), encoding="utf-8")
        reader, writer, token = await Bridge._open_windows(good)
        assert token == "tok-123"
        writer.close()
        for bad in ({"port": port}, {"port": "x", "token": "t"}, {"port": port, "token": 5}, []):
            (tmp_path / "bad.json").write_text(json.dumps(bad), encoding="utf-8")
            assert await Bridge._open_windows(tmp_path / "bad.json") is None, bad
        assert await Bridge._open_windows(tmp_path / "missing.json") is None
        listener.close()
        await asyncio.wait_for(listener.wait_closed(), 5)

    asyncio.run(run())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only end to end")
def test_windows_serve_and_bridge_end_to_end(monkeypatch, tmp_path):
    import freefall.mcp as mcp

    async def run():
        ready = asyncio.get_running_loop().create_future()

        real_listen = server.listen

        @asynccontextmanager
        async def capture_port(*args, **kwargs):
            async with real_listen(*args, **kwargs) as listener:
                ready.set_result(listener.sockets[0].getsockname()[1])
                yield listener

        control = tmp_path / "control.json"
        monkeypatch.setattr(server, "listen", capture_port)
        monkeypatch.setattr(server, "socket_path", lambda port: control)
        monkeypatch.setattr(mcp, "socket_path", lambda port: control)
        task = asyncio.create_task(server.serve("127.0.0.1", 0, Config()))
        try:
            await asyncio.wait_for(ready, 5)
            for _ in range(100):
                if control.exists():
                    break
                await asyncio.sleep(0.01)
            bridge = Bridge()
            # No app connected: the brain answers offline and the bridge uses
            # its local dry-run session.
            assert isinstance(await bridge.call("tasks"), list)
            await bridge.close()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert not control.exists()

    asyncio.run(run())
