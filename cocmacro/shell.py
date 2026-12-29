"""The Windows side: hotkeys that work while you are tabbed out, and the tray icon."""

import ctypes
import logging
import sys
import threading

log = logging.getLogger("coc")
HOTKEYS = {"start": "F6", "stop": "F7", "pause": "F8"}
MODS = {"ctrl": 2, "alt": 1, "shift": 4}
WM_HOTKEY, WM_RELOAD, NOREPEAT = 0x0312, 0x8001, 0x4000


def parse_hotkey(text):
    """'Ctrl+F6' -> (modifier bits, key code). '' means no hotkey. Raises ValueError if it cannot be one."""
    parts = [p.strip().lower() for p in str(text).split("+") if p.strip()]
    if not parts:
        return None
    *mods, k = parts
    if any(m not in MODS for m in mods):
        raise ValueError("Use Ctrl, Alt or Shift with one other key")
    bits = 0
    for m in mods:
        bits |= MODS[m]
    if k[0] == "f" and k[1:].isdigit() and 1 <= int(k[1:]) <= 12:
        if not bits and k == "f12":
            raise ValueError("Windows keeps F12 for itself. Pick another key.")
        return bits, 0x70 + int(k[1:]) - 1
    if len(k) == 1 and k.isascii() and k.isalnum():
        if not bits & 3:
            raise ValueError("Letters and numbers need Ctrl or Alt, or you could not type them anymore")
        return bits, ord(k.upper())
    raise ValueError("Use F1 to F11, or Ctrl or Alt with a letter or number")


def clean_hotkeys(new):
    """Checks all three together. Raises ValueError with a plain message."""
    out = {k: str(new.get(k, v)).strip() for k, v in HOTKEYS.items()}
    parsed = [p for p in map(parse_hotkey, out.values()) if p]
    if len(set(parsed)) < len(parsed):
        raise ValueError("Each hotkey must be different")
    return out


class Hotkeys:
    """Windows calls these even when a game or browser is in front."""

    def __init__(self, press):
        self.press, self.keys, self.failed, self.thread_id = press, {}, [], None
        self.ready = threading.Event()

    def set(self, keys):
        self.keys = clean_hotkeys(keys)
        if sys.platform != "win32":
            return
        self.ready.clear()
        if self.thread_id is None:
            threading.Thread(target=self._loop, daemon=True).start()
        else:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_RELOAD, 0, 0)
        self.ready.wait(3)

    def _register(self, user32):
        self.failed = []
        for i, (name, text) in enumerate(self.keys.items(), 1):
            user32.UnregisterHotKey(None, i)
            combo = parse_hotkey(text)
            if combo and not user32.RegisterHotKey(None, i, combo[0] | NOREPEAT, combo[1]):
                self.failed.append(text)                 # another program already uses it
        self.ready.set()

    def _loop(self):
        from ctypes import wintypes
        user32, msg = ctypes.windll.user32, wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)            # creates this thread's message queue
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self._register(user32)
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_RELOAD:
                self._register(user32)
            elif msg.message == WM_HOTKEY:
                try:
                    self.press(list(self.keys)[msg.wParam - 1])
                except Exception as e:
                    log.warning("Hotkey: %s", e)


def tray_icon(show, press, quit_app):
    """The icon next to the clock. Returns it, or None where trays do not exist."""
    try:
        import pystray
        from PIL import Image, ImageDraw
        im = Image.new("RGBA", (64, 64))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((2, 2, 62, 62), 16, fill="#2e3137")
        d.rounded_rectangle((14, 14, 32, 50), 6, fill="#a6daf5")
        d.rounded_rectangle((36, 26, 50, 50), 6, fill="#f7c1d5")
        item = pystray.MenuItem
        icon = pystray.Icon("clash-macro", im, "Clash Macro", pystray.Menu(
            item("Show window", lambda *_: show(), default=True), item("Start", lambda *_: press("start")),
            item("Pause", lambda *_: press("pause")), item("Stop", lambda *_: press("stop")),
            pystray.Menu.SEPARATOR, item("Quit", lambda *_: quit_app())))
        icon.run_detached()
        return icon
    except Exception as e:
        log.warning("No tray icon: %s", e)
        return None
