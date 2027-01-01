"""A pretend GitHub with one release. Its file can be read in parts, like the real one.

    python tests/update_server.py <old folder> <port>      serves that folder as version 999999, with a changed .exe and page"""

import io
import json
import os
import re
import sys
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def serve(data, build, port=0):
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/latest":
                url = f"http://127.0.0.1:{self.server.server_port}/file"
                body = json.dumps({"tag_name": f"build-{build}", "assets": [
                    {"name": "SakuraMacro-windows.zip", "browser_download_url": url, "size": len(data)}]}).encode()
                self.send_response(200)
            else:
                a, b = map(int, re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
                body = data[a:b + 1]
                asked.append(len(body))
                self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.asked = asked
    return srv


def packed(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


if __name__ == "__main__":
    root, files = sys.argv[1], {}
    for folder, _, names in os.walk(root):
        for n in names:
            path = os.path.join(folder, n)
            with open(path, "rb") as fh:
                files[os.path.relpath(path, root).replace("\\", "/")] = fh.read()
    files["SakuraMacro.exe"] += b"new"
    files["_internal/cocmacro/web/build.txt"] = b"999999"
    files["_internal/cocmacro/web/app.js"] += b"\n// changed\n"
    library = io.BytesIO(files["_internal/base_library.zip"])       # Windows keeps this one locked while the program runs
    with zipfile.ZipFile(library, "a") as z:
        z.writestr("changed.txt", "x")
    files["_internal/base_library.zip"] = library.getvalue()
    serve(packed(files), 999999, int(sys.argv[2])).serve_forever()
