import argparse
import logging
import sys
import threading
import time
import webbrowser

from . import config
from .manager import Manager, notify
from .server import make_server
from .shell import tray_icon


def main():
    ap = argparse.ArgumentParser(description="Clash of Clans macro")
    ap.add_argument("--browser", action="store_true", help="open in your browser instead of its own window")
    ap.add_argument("--no-open", action="store_true", help="only run the server")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--self-test", action="store_true", help="check that text reading works, then quit")
    ap.add_argument("--updated", action="store_true", help="started by the old version, which is still closing")
    a = ap.parse_args()
    if sys.stdout is None:                            # the .exe has no console
        sys.stdout = sys.stderr = open("nul" if sys.platform == "win32" else "/dev/null", "w")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if a.self_test:
        sys.exit(self_test())
    end = time.time() + (30 if a.updated else 0)
    while not (alone := config.only_one()) and time.time() < end:
        time.sleep(0.3)
    if not alone:
        notify("Sakura Macro is already open", "Find its icon next to the clock. An older version counts too: right-click the icon to quit it.")
        return
    m = Manager()
    m.set_hotkeys()
    srv = make_server(m, a.port)
    url = f"http://127.0.0.1:{srv.server_port}/"
    threading.Thread(target=lambda: _scan(m), daemon=True).start()
    if not a.browser and not a.no_open:
        try:
            window(m, url)
            return
        except Exception as e:                        # no WebView2 on this PC: use the browser
            print("Opening in the browser instead:", e)
    if not a.no_open:
        webbrowser.open(url)
    print("Running at", url, "- press Ctrl+C to quit", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def window(m, url):
    """Its own window. Closing it hides it next to the clock, so the macro keeps going."""
    import webview
    win = webview.create_window("Sakura Macro", url, width=1180, height=820, min_size=(900, 620),
                                background_color="#fff6f9" if m.settings.data["app"].get("theme") == "light" else "#211f24")
    state = {"quit": False, "told": False}

    def show():
        win.show()
        win.restore()

    def quit_app():
        state["quit"] = True
        for w in list(m.workers.values()):
            w.stop()
        win.destroy()

    m.update.quit = quit_app
    icon = tray_icon(show, m.press, quit_app)

    def closing():
        if state["quit"] or not icon or not m.settings.data["app"].get("tray", True):
            return True
        win.hide()
        if not state["told"]:
            state["told"] = True
            notify("Sakura Macro is still open", "Find it next to the clock. Right-click it to quit.")
        return False

    win.events.closing += closing
    webview.start()
    for w in list(m.workers.values()):
        w.stop()
    if icon:
        icon.stop()
    m.wait()


def self_test():
    """Reads a drawn button. Used to check that the .exe was packed with everything it needs."""
    import cv2
    import numpy as np

    from .vision import Screen, reader
    reader._load("openvino")
    img = np.full((900, 1600, 3), 60, np.uint8)
    cv2.putText(img, "Return Home", (560, 460), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 5)
    ok = Screen(img).find("Return Home") is not None
    print("Reading works" if ok else "Reading does not work")
    return 0 if ok else 1


def _scan(m):
    try:
        m.scan()
    except Exception as e:
        logging.getLogger("coc").warning("Could not look for emulators: %s", e)
    from .vision import reader
    reader.ready()                                       # takes a few seconds, so before you press Start


if __name__ == "__main__":
    main()
