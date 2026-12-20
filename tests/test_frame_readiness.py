from __future__ import annotations

import asyncio

from freefall.capture.ring import FrameRing
from freefall.server.frame_readiness import FrameReadiness
from freefall.types import Frame


class Clock:
    def __init__(self, value=10.0):
        self.value = value

    def now(self):
        return self.value


def frame(meta=None, t=10.0):
    return Frame(b"jpeg", 1, 1, t, meta=meta or {})


def test_a_cleared_hold_rejects_pre_hold_frame_but_accepts_post_clear_frame():
    clock = Clock()
    readiness = FrameReadiness(clock, FrameRing())
    before = frame(readiness.frame_meta())

    readiness.note_frames_held("password field")
    readiness.note_frames_held(None)
    after = frame(readiness.frame_meta())

    assert readiness.frame_hold(before) == ("password field", 10.0)
    assert readiness.frame_hold(after) is None
    assert after.meta["hold_generation"] == 1
    assert readiness.held_message() == "held: waiting for a fresh frame after the app resumed sending the screen"


def test_a_planner_can_enter_while_the_client_hold_is_still_active():
    async def run():
        readiness = FrameReadiness(Clock(), FrameRing())
        readiness.note_frames_held("password field")
        await readiness.wait(allow_held=True)

    asyncio.run(run())


def test_fresh_after_requires_a_frame_after_the_invalidation_time():
    async def run():
        clock = Clock(10.0)
        ring = FrameRing()
        readiness = FrameReadiness(clock, ring)
        ring.push(frame(t=9.0))
        readiness.fresh_after = 10.0
        work = asyncio.create_task(readiness.wait())
        await asyncio.sleep(0)
        assert not work.done()
        ring.push(frame(t=11.0))
        await work
        assert readiness.fresh_after is None

    asyncio.run(run())


def test_second_clear_requires_both_current_generation_and_strictly_newer_time():
    async def run():
        ring = FrameRing()
        readiness = FrameReadiness(Clock(), ring)
        readiness.note_frames_held("first")
        readiness.note_frames_held(None)
        previous = frame(readiness.frame_meta(), t=12.0)
        ring.push(previous)
        assert readiness.is_ready(previous)

        readiness.note_frames_held("second")
        during = frame(readiness.frame_meta(), t=13.0)
        ring.push(during)
        readiness.note_frames_held(None)
        boundary = frame(readiness.frame_meta(), t=14.0)
        ring.push(boundary)
        readiness.fresh_after = boundary.t
        assert readiness.frame_hold(boundary) is None
        assert not readiness.is_ready(boundary)

        # Let wait scan the buffered frames before a usable one arrives.
        work = asyncio.create_task(readiness.wait())
        await asyncio.sleep(0)
        assert not work.done()
        current = frame(readiness.frame_meta(), t=15.0)
        ring.push(current)
        await asyncio.wait_for(work, timeout=1)
        assert readiness.fresh_after is None
        assert readiness.is_ready(current)

        # No cutoff remains. Only the generation distinguishes these frames.
        assert readiness.is_ready(boundary)
        assert not readiness.is_ready(previous)
        assert not readiness.is_ready(during)

    asyncio.run(run())
