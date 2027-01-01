"""Lets a packed .exe update itself for real: python tests/update_windows.py dist/SakuraMacro (only on Windows)"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

here, dist = os.path.dirname(os.path.abspath(__file__)), os.path.abspath(sys.argv[1])
root = os.path.join(tempfile.mkdtemp(), "SakuraMacro")
shutil.copytree(dist, root, ignore=shutil.ignore_patterns("data"))
for folder in (dist, root):
    name = os.path.join(folder, "_internal", "cocmacro", "web", "build.txt")
    print(name, open(name, "rb").read() if os.path.exists(name) else "is missing", flush=True)
github = subprocess.Popen([sys.executable, os.path.join(here, "update_server.py"), dist, "8124"])
URL = "http://127.0.0.1:8123/"


def ask(path):
    with urllib.request.urlopen(URL, timeout=5) as r:
        token = re.search(r'data-token="([^"]+)"', r.read().decode()).group(1)
    with urllib.request.urlopen(urllib.request.Request(URL + "api/" + path, b"{}", {"X-Token": token}), timeout=5) as r:
        return json.loads(r.read())["update"]


def until(good, seconds=90):
    end, u = time.time() + seconds, None
    while time.time() < end:
        try:
            u = ask("state")
            if good(u):
                return u
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"waited too long, last seen: {u}")


for _ in range(240):                                     # packing the release takes it a while
    try:
        urllib.request.urlopen("http://127.0.0.1:8124/latest", timeout=5).close()
        break
    except OSError:
        time.sleep(0.5)
try:
    real = subprocess.Popen([os.path.join(root, "SakuraMacro.exe"), "--no-open", "--port", "8123"])
    seen = until(lambda u: u["looked"])                  # the real GitHub, so that its certificate is checked too
    print("GitHub itself:", seen)
    assert "CERTIFICATE" not in seen["problem"].upper() and "URLError" not in seen["problem"], seen
    real.kill()
    real.wait()
    time.sleep(1)
    first = subprocess.Popen([os.path.join(root, "SakuraMacro.exe"), "--no-open", "--port", "8123"],
                             env={**os.environ, "COCMACRO_UPDATES": "http://127.0.0.1:8124/latest"})
    print("open:", until(lambda u: u["new"] == 999999))
    with open(os.path.join(root, "data", "mine.txt"), "w") as fh:
        fh.write("keep")
    ask("update")
    print("updated:", until(lambda u: u["build"] == 999999 or u["error"]))
    assert first.wait(20) == 0
    with open(os.path.join(root, "SakuraMacro.exe"), "rb") as fh:
        assert fh.read().endswith(b"new")
    with zipfile.ZipFile(os.path.join(root, "_internal", "base_library.zip")) as z:
        assert "changed.txt" in z.namelist()
    assert os.path.exists(os.path.join(root, "data", "mine.txt"))
    assert ask("state")["build"] == 999999
finally:
    github.kill()
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/IM", "SakuraMacro.exe"], capture_output=True)
