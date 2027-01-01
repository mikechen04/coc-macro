"""New versions install themselves. GitHub builds one for every change that is merged. The window shows a button, and a
press on it fetches only the files that changed, puts them in place and starts the macro again. Settings are not touched."""

import io
import json
import logging
import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
import zlib

log = logging.getLogger("coc")
API = "https://api.github.com/repos/mikechen04/coc-macro/releases/latest"
FILE = "SakuraMacro-windows.zip"
EVERY = 3600


def build():
    """The number of this version. 0 when it runs from source."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "build.txt")) as fh:
            return int(fh.read())
    except (OSError, ValueError):
        return 0


def trusted():
    """Windows only hands Python the certificates that were used on this PC before, so GitHub's can be missing. The
    packed list has them, and the PC's own ones are for people behind a virus scanner that reads along."""
    c = ssl.create_default_context()
    try:
        import certifi
        c.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return c


def _open(url, headers=None):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "SakuraMacro", **(headers or {})}),
                                  timeout=30, context=trusted() if url.startswith("https") else None)


class Remote(io.RawIOBase):
    """A file on a web server that is read in pieces, so an update of 10 MB does not load the whole 160 MB."""

    def __init__(self, url, size):
        self.url, self.direct, self.size, self.at, self.got = url, url, size, 0, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, to, whence=0):
        self.at = max(0, to + (0, self.at, self.size)[whence])
        return self.at

    def readinto(self, b):
        n = min(len(b), self.size - self.at)
        if n <= 0:
            return 0
        for left in (2, 1, 0):
            try:
                with _open(self.direct, {"Range": f"bytes={self.at}-{self.at + n - 1}"}) as r:
                    if r.status != 206:
                        raise OSError("the server does not send parts of a file")
                    self.direct, data = r.geturl(), r.read()          # GitHub sends each request on to another server
                if len(data) != n:
                    raise OSError("the connection was cut")
                break
            except OSError:
                self.direct = self.url                   # that address only works for some minutes
                if not left:
                    raise
                time.sleep(1)
        b[:n] = data
        self.at += n
        self.got += n
        return n


def _crc(path):
    crc = 0
    with open(path, "rb") as fh:
        while part := fh.read(1 << 20):
            crc = zlib.crc32(part, crc)
    return crc


def changed(z, root):
    """The files of the new version that are not the same here, and the program's own files that it no longer has."""
    new, out = set(), []
    for i in z.infolist():
        name = i.filename.replace("\\", "/")
        if i.is_dir():
            continue
        if name != "SakuraMacro.exe" and not name.startswith("_internal/") or ".." in name.split("/"):
            continue                                     # nothing but the program: never the settings
        new.add(os.path.normcase(os.path.normpath(name)))
        here = os.path.join(root, *name.split("/"))
        if not os.path.isfile(here) or os.path.getsize(here) != i.file_size or _crc(here) != i.CRC:
            out.append(i)
    if os.path.normcase("SakuraMacro.exe") not in new:
        raise ValueError("the new version is not complete")
    gone = []
    for folder, _, files in os.walk(os.path.join(root, "_internal")):
        names = [os.path.relpath(os.path.join(folder, f), root) for f in files]
        gone += [n for n in names if os.path.normcase(n) not in new]
    return out, gone


# Windows keeps this file locked while the program runs, so it is moved after the program has closed.
LOCKED = os.path.join("_internal", "base_library.zip")
FINISH = """@echo off
for /l %%i in (1,1,60) do (
  move /y "update\\new\\_internal\\base_library.zip" "_internal\\base_library.zip" >nul 2>&1 && goto done
  ping -n 2 127.0.0.1 >nul
)
:done
start "" SakuraMacro.exe %*
"""


def swap(root, stage, names, gone):
    """Windows does not let a running program be overwritten, but it can be moved away. All files change, or none."""
    done = []

    def move(a, b):
        os.makedirs(os.path.dirname(b), exist_ok=True)
        for left in range(20, -1, -1):
            try:
                os.replace(a, b)
                break
            except PermissionError:                      # a virus scanner looks at it
                if not left:
                    raise
                time.sleep(0.1)
        done.append((a, b))
    try:
        for n in [n for n in (*names, *gone) if os.path.normcase(n) != os.path.normcase(LOCKED)]:
            here = os.path.join(root, n)
            if os.path.exists(here):
                move(here, os.path.join(stage, "old", n))
            if n in names:
                move(os.path.join(stage, "new", n), here)
    except OSError:
        for a, b in reversed(done):
            os.replace(b, a)
        raise


class Updater:
    def __init__(self, root=None, api=None):
        self.root = root or (os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else "")
        self.api = api or os.environ.get("COCMACRO_UPDATES") or API
        self.build, self.next, self.new, self.state, self.error, self.done = build(), 0, None, "", "", 0
        self.lock, self.looking, self.looked, self.problem = threading.Lock(), False, False, ""
        self.quit = lambda: os._exit(0)
        if self.root:
            shutil.rmtree(os.path.join(self.root, "update"), ignore_errors=True)       # what the last update moved away

    def view(self):
        """For the window. Also looks for a new version now and then, without making the window wait."""
        if self.root and self.build and not self.looking and time.time() >= self.next:
            self.looking, self.next = True, time.time() + EVERY
            threading.Thread(target=self.look, daemon=True).start()
        return {"build": self.build, "new": self.new["build"] if self.new else 0, "state": self.state, "error": self.error,
                "done": self.done, "looking": self.looking, "looked": self.looked, "problem": self.problem}

    def look(self):
        try:
            with _open(self.api) as r:
                d = json.loads(r.read())
            n = int(str(d["tag_name"]).rpartition("-")[2])
            file = next(a for a in d["assets"] if a["name"] == FILE)
            if n > self.build:
                self.new = {"build": n, "url": file["browser_download_url"], "size": int(file["size"])}
            self.problem = ""
        except Exception as e:                           # no internet, or no version was published yet
            log.warning("Could not look for a new version: %s", e)
            self.problem, self.next = f"{type(e).__name__}: {e}", time.time() + 600
        finally:
            self.looking, self.looked = False, True

    def start(self):
        with self.lock:
            if not self.new or self.state:
                return
            self.state, self.error, self.done = "loading", "", 0
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.install()
            self.state = "restarting"
            again = [a for a in sys.argv[1:] if a != "--updated"]
            start = [os.path.join(self.root, "SakuraMacro.exe")]
            if os.path.exists(os.path.join(self.root, "update", "new", LOCKED)):
                with open(os.path.join(self.root, "update", "finish.cmd"), "w", encoding="ascii", newline="\r\n") as fh:
                    fh.write(FINISH)
                start = ["cmd", "/c", os.path.join("update", "finish.cmd")]
            subprocess.Popen([*start, *again, "--updated"], cwd=self.root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True)
            time.sleep(1.5)                              # so that the window can still say it
            self.quit()
            time.sleep(12)                               # still here: the new one is waiting for this one to end
            os._exit(0)
        except Exception as e:
            log.warning("The update did not work: %s", e)
            self.state, self.error = "", f"The update did not work, so nothing was changed: {e}"

    def install(self):
        stage = os.path.join(self.root, "update")
        shutil.rmtree(stage, ignore_errors=True)
        with zipfile.ZipFile(io.BufferedReader(Remote(self.new["url"], self.new["size"]), 1 << 20)) as z:
            files, gone = changed(z, self.root)
            total, got, names = sum(i.file_size for i in files) or 1, 0, []
            for i in files:
                name = os.path.normpath(i.filename)
                to = os.path.join(stage, "new", name)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with z.open(i) as src, open(to, "wb") as out:      # its check number is compared at the end
                    while part := src.read(1 << 18):
                        out.write(part)
                        got += len(part)
                        self.done = round(100 * got / total)     # nearly all of it is one file
                names.append(name)
        swap(self.root, stage, names, gone)
        log.info("Updated to version %s: %d files changed", self.new["build"], len(names))
