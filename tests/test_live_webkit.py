"""WebKit call transport against a fake helper process (no network, no Mac UI)."""

from __future__ import annotations

import asyncio
import stat
import sys

import pytest

from freefall.live import webkit as wk
from freefall.providers.base import ProviderError

FAKE_HELPER = (
    "#!"
    + sys.executable
    + """
import json, sys
print(json.dumps({"type": "ready"}), flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    cmd = msg.get("cmd")
    if cmd == "offer":
        print(json.dumps({"type": "offer", "sdp": "FAKE-OFFER"}), flush=True)
        print(json.dumps({"type": "event", "event": {"type": "session.started"}}), flush=True)
    elif cmd == "event":
        print(json.dumps({"type": "event", "event": {"type": "echo", "seen": msg.get("event")}}), flush=True)
    elif cmd == "close":
        break
"""
)


def _fake_helper(tmp_path, script=FAKE_HELPER) -> str:
    # Windows ignores the shebang line and cannot launch the extensionless
    # file (WinError 193), so the fake helper is a .py file there and the
    # transport starts it through the interpreter (see webkit._start).
    path = tmp_path / ("freefall-call-helper.py" if sys.platform == "win32" else "freefall-call-helper")
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_helper_path_missing_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("FREEFALL_CALL_HELPER", raising=False)
    with pytest.raises(ProviderError, match="helper not found"):
        wk.helper_path(tmp_path / "nope")


def test_offer_answer_event_roundtrip(tmp_path, monkeypatch):
    asyncio.run(_roundtrip(tmp_path, monkeypatch))


async def _roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEFALL_CALL_HELPER", _fake_helper(tmp_path))
    t = wk.WebKitCallTransport(silent=True)
    assert t.owns_client_audio is True
    assert await t.offer() == "FAKE-OFFER"
    await t.answer("FAKE-ANSWER")
    await t.send_audio(b"\x00\x00", 24_000)  # no-op, must not raise
    await t.send_event({"type": "session.context.append", "content": []})
    seen = []

    async def take_two():
        async for kind, payload in t.incoming():
            seen.append((kind, payload))
            if len(seen) == 2:
                return

    await asyncio.wait_for(take_two(), timeout=5)
    assert seen[0] == ("event", {"type": "session.started"})
    assert seen[1][0] == "event"
    assert seen[1][1]["type"] == "echo"
    assert seen[1][1]["seen"]["type"] == "session.context.append"
    await t.close()
    await t.close()  # idempotent


def test_webkit_transport_only_on_macos(monkeypatch):
    monkeypatch.setattr(wk.sys, "platform", "linux")
    assert wk.webkit_transport() is None
    monkeypatch.setattr(wk.sys, "platform", "darwin")
    assert isinstance(wk.webkit_transport(), wk.WebKitCallTransport)


def test_create_uses_webkit_transport_on_macos(monkeypatch):
    from freefall.config import Config
    from freefall.live import make_backend
    from freefall.live.chatgpt import ChatGPTLiveBackend

    monkeypatch.setattr(wk.sys, "platform", "darwin")
    b = make_backend("chatgpt-live:default", Config())
    assert isinstance(b, ChatGPTLiveBackend)
    assert isinstance(b.transport, wk.WebKitCallTransport)


@pytest.mark.parametrize("report", [False, True])
def test_helper_exits_during_offer(tmp_path, report):
    # Wait for the request so this exercises offer negotiation, not startup.
    script = (
        f"#!{sys.executable}\n"
        + """
import json, sys
print(json.dumps({"type": "ready"}), flush=True)
assert json.loads(sys.stdin.readline())["cmd"] == "offer"
"""
    )
    if report:
        script += 'print(json.dumps({"type": "error", "message": "offer failed"}), flush=True)\n'

    async def run():
        transport = wk.WebKitCallTransport(helper=_fake_helper(tmp_path, script), silent=True)
        try:
            expected = "offer failed" if report else "stopped before sending"
            with pytest.raises(ProviderError, match=expected):
                await asyncio.wait_for(transport.offer(), timeout=5)
        finally:
            await transport.close()

    asyncio.run(run())
