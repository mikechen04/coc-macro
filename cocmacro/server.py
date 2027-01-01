"""The window's little web server. It only listens on this PC, and every request needs a secret
that only the macro's own page knows, so other websites cannot control it."""

import json
import logging
import mimetypes
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from . import adb, config, presets
from .shell import HOTKEYS

WEB = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                   "cocmacro", "web")


def make_server(manager, port=0):
    token = secrets.token_urlsafe(24)

    def api(path, d):
        m = manager
        if path == "state":
            return m.view()
        if path == "presets":
            units = {"troops": presets.TROOPS, "sieges": presets.SIEGES, "spells": presets.SPELLS,
                     "heroes": {full: (0,) for full in presets.HERO_NAMES.values()}}
            prof = m.profile(d["id"]) if d.get("id") else {}
            second = m.backup_for(d["id"]) if d.get("id") else None
            return {"backup": second["id"] if second else "",
                    "presets": presets.all_presets(m.edits.data, prof.get("locked"), prof.get("space")),
                    "limits": {th: presets.limits(th) for th in presets.TROOP_SPACE},
                    "first": {**presets.FIRST, **{full: presets.HEROES_IN_LINKS[h][1] for h, full in presets.HERO_NAMES.items()}},
                    "swaps": sorted({u for t in presets.SWAPS.values() for u in t} | presets.built_units()),
                    "pictures": config.pictures(u for t in units.values() for u in t),
                    "units": {k: {u: v[0] for u, v in t.items()} for k, t in units.items()}}
        if path == "preset":
            m.edit_preset(d["id"], d.get("edit"))
            return {}
        if path == "profile":
            m.current = d["id"]
            if "set" in d:
                m.set_profile(d["id"], d["set"])
            return m.profile(d["id"])
        if path == "pictures":
            folder = os.path.join(config.data_dir(), "pictures")
            os.makedirs(folder, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(folder)
            return {"folder": folder}
        if path == "look":
            m.update.next = 0
            return m.view()
        if path == "update":
            if any(w.state != "stopped" for w in m.workers.values()):
                raise ValueError("Press Stop first. The macro starts again after the update.")
            m.update.start()
            return m.view()
        if path == "scan":
            m.scan(bool(d.get("probe")), bool(d.get("keep")))
            return m.view()
        if path == "app":
            if "set" in d:
                m.settings.data["app"].update({k: str(v).strip().strip('"') for k, v in d["set"].items()
                                               if k in ("adb", "ld_dir")})
                if "tray" in d["set"]:
                    m.settings.data["app"]["tray"] = bool(d["set"]["tray"])
                if d["set"].get("theme") in ("dark", "light"):
                    m.settings.data["app"]["theme"] = d["set"]["theme"]
                m.settings.save()
                if "hotkeys" in d["set"]:
                    m.set_hotkeys({k: str(v) for k, v in dict(d["set"]["hotkeys"]).items() if k in HOTKEYS})
            app = m.settings.data["app"]
            return {"tray": True, "hotkeys": HOTKEYS, **app, "found_adb": adb.find_adb(app["adb"], app["ld_dir"]), "found_ld": adb.ld_folder(app["ld_dir"])}
        if path in ("start", "pause", "stop"):
            getattr(m.worker(d["id"]), path)()
            return {}
        if path == "profiles":
            m.change_profile(d["id"], d["do"], d.get("profile", ""), d.get("name", ""), d.get("levels"))
            return m.view()
        if path == "answer":
            m.worker(d["id"]).answer(d["question"], d["answer"])
            return {}
        if path == "shot":
            return m.grab(d["id"])
        if path == "inspect":
            return m.inspect(d["id"])
        if path == "teach":
            m.teach(d["id"], d["name"], d["box"])
            return {}
        if path == "zoom":
            return {"ok": m.worker(d["id"]).connected().zoom_out()}
        if path == "army":
            prof = m.profile(d["id"])
            p = presets.get(m.edits.data, d["preset"], prof["locked"], prof["space"])
            if not p or not p["link"]:
                raise ValueError("This preset has no army link")
            m.worker(d["id"]).connected().open_link(p["link"])
            return {}
        if path == "resolution":
            if m.worker(d["id"]).state != "stopped":
                raise ValueError("Press Stop first. Changing the size restarts LDPlayer.")
            w, h, dpi = (int(d[k]) for k in ("w", "h", "dpi"))
            if not (640 <= h <= 2160 or 640 <= w <= 3840) or not 960 <= w <= 3840 or not 540 <= h <= 2160 or w <= h:
                raise ValueError("Use a wide size between 960x540 and 3840x2160")
            if m.worker(d["id"]).state != "stopped":
                raise ValueError("Stop the macro first")
            return {"message": m.worker(d["id"]).device().set_resolution(w, h, max(120, min(640, dpi)))}
        raise KeyError(path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, kind="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _ours(self):
            host = self.headers.get("Host", "")
            return host.split(":")[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            path = self.path.split("?")[0].lstrip("/") or "index.html"
            root = WEB
            if path.startswith("pictures/"):             # your own troop pictures
                root, path = os.path.join(config.data_dir(), "pictures"), unquote(path.removeprefix("pictures/"))
            full = os.path.normpath(os.path.join(root, path))
            if not self._ours() or not full.startswith(root + os.sep) or not os.path.isfile(full):
                return self._send(404, b"{}")
            with open(full, "rb") as fh:
                body = fh.read()
            if path == "index.html":
                theme = b"light" if manager.settings.data["app"].get("theme") == "light" else b"dark"
                body = body.replace(b"__TOKEN__", token.encode()).replace(b"__THEME__", theme)
            self._send(200, body, mimetypes.guess_type(full)[0] or "application/octet-stream")

        def do_POST(self):
            if not self._ours() or not secrets.compare_digest(self.headers.get("X-Token", ""), token):
                return self._send(403, b'{"error":"Not allowed"}')
            try:
                size = min(int(self.headers.get("Content-Length", 0)), 1_000_000)
                data = json.loads(self.rfile.read(size) or b"{}")
                out = api(self.path.removeprefix("/api/"), data)
                self._send(200, json.dumps(out).encode())
            except (ValueError, KeyError, TypeError, adb.DeviceError) as e:
                msg = str(e) if not isinstance(e, (KeyError, TypeError)) else f"Bad request ({e})"
                self._send(400, json.dumps({"error": msg}).encode())
            except Exception as e:                       # a bug: the window shows it instead of a lost connection
                logging.getLogger("coc").exception("Unexpected error")
                self._send(500, json.dumps({"error": f"Unexpected error: {e}"}).encode())

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.token = token
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
