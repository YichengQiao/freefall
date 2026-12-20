"""Offline Windows Background replay. A table number is local to its frame."""

import asyncio

import pytest

from brain_host import as_brain_host
from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server.session import Session
from freefall.types import Frame


@pytest.mark.parametrize("case", ["stable", "new_table", "new_number", "new_field", "appending", "renumber_and_append"])
def test_element_repeats_across_tables(case, monkeypatch):
    as_brain_host(monkeypatch, "windows")

    async def replay():
        s = Session(Config(provider="fake", decider="fake"))
        s.local = False
        s.modes = {"background", "dry-run"}
        s.mode = "background"
        s.platform = "windows"
        s.target_app = "Fixture"
        sent = []

        def number(i):
            return 27 + i if case in ("new_number", "renumber_and_append") else 27

        def update(i):
            moved = case in ("new_field", "appending", "renumber_and_append")
            s.ring.push(Frame(b"fake" + bytes([i if moved else 0]), 800, 600, i / 100, changed=not i or moved))
            field = dict(n=number(i), role="field", title="Search", x=10, y=10, w=300, h=40)
            if case == "new_field":
                field.update(title=f"Field {i}", y=10 + i * 50)
            if case in ("appending", "renumber_and_append"):
                field.update(value="sample" * i)
            table = "t0" if case == "stable" else f"t{i}"
            s.elements.receive(dict(frame=[800, 600], frame_seq=s.ring.seq, table=table, elements=[field]))

        async def emit(*args, **kwargs):
            pass

        async def request(key, kind, timeout, *, cmds):
            sent.append(cmds[0]["element"])
            update(len(sent))
            return {"ok": True, "via": "ax-value"}

        s.emit, s.request = emit, request
        try:
            update(0)
            script = [f'type #{number(i)} "sample"\n' for i in range(3)]
            brain = s.brain(model=FakeProvider(script=script))
            brain.cfg.max_turns = 3
            brain.cfg.app_response_timeout_s = 0  # request already pushed the next frame synchronously
            result = await brain.run(
                "Fill each field with sample" if case == "new_field" else "Type sample into Search"
            )
            assert result.status == ("max_turns" if case == "new_field" else "stuck")
            assert [e["table"] for e in sent] == ["t0" if case == "stable" else f"t{i}" for i in range(len(sent))]
            assert [e["n"] for e in sent] == [number(i) for i in range(len(sent))]
            assert len(sent) == (3 if case == "new_field" else 2)
        finally:
            await s.close()

    asyncio.run(replay())
