"""Each case starts a separate fixture on a private Xvfb display."""

import asyncio
import json
import os
import sys

from websockets.asyncio.server import serve


async def case(x, y, label):
    app = await asyncio.create_subprocess_exec(
        sys.executable, "buttons.py", str(x), str(y), stdout=asyncio.subprocess.PIPE
    )
    receipt = asyncio.Event()
    client = None

    async def handle(ws):
        sent = False
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            e = json.loads(raw)
            if e["type"] == "session.create":
                e.update(
                    type="session.created",
                    session="s_1",
                    data={
                        "session": "s_1",
                        "brain": "freefall/0.2",
                        "provider": "fake:demo",
                        "decider": "local",
                        "stt": "off",
                        "voice_local": False,
                    },
                )
                await ws.send(json.dumps(e))
            if e["type"] == "ax.elements" and not sent:
                table = e["data"]
                buttons = [b for b in table["elements"] if b["role"] == "button"]
                rows = {b["title"]: b for b in buttons}
                print(
                    (x, y), [(b["title"], b["x"], b["y"]) for b in buttons], flush=True
                )
                assert len(buttons) == 3 and set(rows) == {"7", "1", "="}, (
                    "missing or duplicate buttons"
                )
                assert rows["1"]["y"] - rows["7"]["y"] == 96, (
                    "wrong vertical separation"
                )
                assert rows["="]["x"] - rows["1"]["x"] == 275, (
                    "wrong horizontal separation"
                )
                n = rows[label]["n"]
                seq = table["frame_seq"]
                cmd = {
                    "cmd_id": "c_000000000001",
                    "line": f"press #{n}",
                    "seq": seq,
                    "frame_seq": seq,
                    "mode": "background",
                    "element": {"table": table["table"], "n": n},
                }
                sent = True
                await ws.send(
                    json.dumps(
                        {
                            "type": "computer.commands",
                            "id": "evt_0000000000000002",
                            "session": "s_1",
                            "ts": 0.1,
                            "data": {"cmds": [cmd]},
                        }
                    )
                )
            if e["type"] == "computer.command.results":
                (result,) = e["data"]["results"]
                assert sent and result["ok"] and result["cmd_id"] == cmd["cmd_id"]
                assert result["observed"]["via"] == "ax-press"
                assert result["observed"]["element"]["title"] == label
                receipt.set()
                await asyncio.sleep(0.3)
                return

    try:
        assert (await app.stdout.readline()).decode().strip() == f"X11 {x} {y}"
        await asyncio.sleep(0.6)
        async with serve(handle, "127.0.0.1", 0, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            client = await asyncio.create_subprocess_exec(
                sys.argv[1],
                "--brain",
                f"ws://127.0.0.1:{port}/v1/session",
                "--yes",
                "--mode",
                "background",
                "--private",
                "fixture2418",
                "--text",
                "inspect",
                "--seconds",
                "4",
                stdin=asyncio.subprocess.DEVNULL,
            )
            await client.wait()
            assert receipt.is_set(), "no matching ax-press receipt"
            assert (
                await app.stdout.readline()
            ).decode().strip() == "activated " + label
            print("confirmed GTK callback", label)
    finally:
        for p in (client, app):
            if p and p.returncode is None:
                p.terminate()
                await p.wait()


async def main():
    assert not sys.flags.optimize and os.environ["GDK_SCALE"] == "1"
    for args in [(55, 27, "7"), (180, 90, "1"), (0, 0, "=")]:
        await asyncio.wait_for(case(*args), timeout=10)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    if not os.environ.get("CHECK_MARKER") or not os.environ.get("DISPLAY"):
        raise SystemExit("Start this test with bash run.sh")
    asyncio.run(main())
    with open(os.environ["CHECK_MARKER"], "w", encoding="ascii") as marker:
        marker.write("verified\n")
