# GTK 4 element table and activation on X11

Standalone regression check for [Freefall #2418](https://github.com/walidboulanouar/freefall/issues/2418). Use a Linux test environment with Xvfb, xauth, dbus-run-session, AT-SPI, GTK 4 and Python with PyGObject and websockets. Tested on Ubuntu 24.04 under WSL with GTK 4.14.5, Python 3.12 and websockets 16.

Build a trusted Freefall checkout and pass the native Linux binary to the harness from this directory.

```bash
bash run.sh /absolute/path/to/freefall-linux
```

The wrapper starts a private X11 display and D-Bus session. Each position gets a fresh fixture and client. The client uses `--yes` for the private fixture and a loopback WebSocket stub. The stub receives frames in memory, checks three buttons and their relative positions, then requests one press using the current table and frame. It closes after the receipt, so the client can print `brain closed the session`. The wrapper requires both an `ax-press` receipt and the matching GTK callback in all three cases.

| Window origin | Expected button |
| --- | --- |
| (55, 27) | 7 |
| (180, 90) | 1 |
| (0, 0) | = |

Freefall `67d3757` failed at the first empty table. With the six Linux Rust source changes from [#2364](https://github.com/walidboulanouar/freefall/pull/2364) at `b7306af` all three passed. This branch contains only the reproducer. It does not exercise Wayland, stale references, a real model or GNOME Calculator.
