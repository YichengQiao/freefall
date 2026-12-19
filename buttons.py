import ctypes as c
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GdkX11", "4.0")
from gi.repository import GdkX11, GLib, Gtk  # noqa: F401

GLib.set_prgname("fixture2418")
w = Gtk.Window(title="Fixture2418")
w.set_decorated(False)
w.set_default_size(501, 641)
f = Gtk.Fixed()
w.set_child(f)
for label, x, y in [("7", 16, 305), ("1", 16, 401), ("=", 291, 401)]:
    b = Gtk.Button(label=label)
    b.set_size_request(65, 44)
    f.put(b, x, y)
    b.connect("clicked", lambda btn: print("activated", btn.get_label(), flush=True))
w.present()
x = c.CDLL("libX11.so.6")
x.XOpenDisplay.restype = c.c_void_p
d = c.c_void_p(x.XOpenDisplay(None))


def move(a, b):
    x.XMoveWindow(d, w.get_surface().get_xid(), a, b)
    x.XSync(d, 0)
    xx, yy, child = c.c_int(), c.c_int(), c.c_ulong()
    assert x.XTranslateCoordinates(
        d,
        w.get_surface().get_xid(),
        x.XDefaultRootWindow(d),
        0,
        0,
        c.byref(xx),
        c.byref(yy),
        c.byref(child),
    )
    print("X11", xx.value, yy.value, flush=True)
    return False


GLib.timeout_add(250, move, int(sys.argv[1]), int(sys.argv[2]))
loop = GLib.MainLoop()
GLib.timeout_add(12000, loop.quit)
loop.run()
