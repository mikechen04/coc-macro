"""Everything that touches the emulator: screenshots, taps, swipes, pinch, app start/stop.

ADB talks to Android directly, so the PC mouse and keyboard stay free.
"""

import base64
import glob
import logging
import os
import re
import shutil
import socket
import struct
import subprocess
import time

import cv2
import numpy as np

log = logging.getLogger("coc")

PACKAGE = "com.supercell.clashofclans"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # Windows only: no console flashes

LD_VERSIONS = ("LDPlayer14", "LDPlayer9", "LDPlayer64", "LDPlayer4.0")      # newest first
LD_FOLDERS = [rf"{d}:\{p}{v}" for v in LD_VERSIONS for d in "CDEFGH" for p in (
    "LDPlayer\\", "", "Program Files\\LDPlayer\\")]
# Used only for "Find emulators": the usual ADB addresses of other emulators.
OTHER_PORTS = {"BlueStacks": [5555, 5565, 5575], "MuMu": [7555, 16384, 16416], "Nox": [62001, 62025],
               "MEmu": [21503, 21513]}


# The adb.exe that comes with them, for people without LDPlayer. The newest folder wins.
OTHER_ADB = [os.path.join(f"{d}:\\", top, *p) for d in "CDEF" for top in ("Program Files", "Program Files (x86)", "") for p in (
    ("BlueStacks_nxt", "HD-Adb.exe"), ("Netease", "MuMu*", "nx_main", "adb.exe"), ("Netease", "MuMu*", "nx_device", "*", "shell", "adb.exe"),
    ("Netease", "MuMu*", "shell", "adb.exe"), ("Microvirt", "MEmu", "adb.exe"), ("Nox", "bin", "nox_adb.exe"))]


class DeviceError(Exception):
    """The emulator is not reachable or refused a command."""


def _run(cmd, timeout=15, text=True):
    try:
        # adb's server and the emulator stay open after the macro. Started in the macro's folder, they keep Windows from deleting it.
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW, cwd=os.path.expanduser("~"),
                           **({"text": True, "encoding": "utf-8", "errors": "replace"} if text else {}))
    except FileNotFoundError as e:
        raise DeviceError(f"Program not found: {cmd[0]}") from e
    except subprocess.TimeoutExpired as e:
        raise DeviceError("The emulator did not answer in time") from e
    except OSError as e:                                 # blocked, or it needs administrator rights
        raise DeviceError(f"Windows did not start {os.path.basename(cmd[0])}: {e}") from e
    return p


def ld_folders():
    """Every installed LDPlayer, newest version first: the usual places, then the Windows registry."""
    found = list(LD_FOLDERS)
    try:
        import winreg
        for version in (*LD_VERSIONS, "LDPlayer"):
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for maker in ("XuanZhi", "leidian"):
                    try:
                        with winreg.OpenKey(root, rf"Software\{maker}\{version}") as k:
                            found.append(str(winreg.QueryValueEx(k, "InstallDir")[0]))
                    except OSError:
                        continue
    except ImportError:
        pass
    out = {}
    for d in found:
        if d and os.path.isfile(os.path.join(d, "ldconsole.exe")):
            out.setdefault(os.path.normcase(os.path.normpath(d)), d)
    return list(out.values())


def ld_folder(preferred=""):
    """The LDPlayer folder: the one from Settings, else the LDPlayer that is open, else the newest."""
    if preferred and os.path.isfile(os.path.join(preferred, "ldconsole.exe")):
        return preferred
    folders = ld_folders()
    if len(folders) > 1:                                 # LDPlayer 9 and 14 can both be installed
        for d in folders:
            try:
                if any(r["running"] for r in ld_list(d)):
                    return d
            except DeviceError:
                continue
    return folders[0] if folders else ""


def ld_list(folder):
    return parse_list2(_run([os.path.join(folder, "ldconsole.exe"), "list2"]).stdout)


def find_adb(preferred="", ld_dir=""):
    folder = ld_folder(ld_dir)
    for p in (preferred, os.path.join(folder, "adb.exe") if folder else "", shutil.which("adb") or ""):
        if p and os.path.isfile(p):
            return p
    return next((p for pattern in OTHER_ADB for p in sorted(glob.glob(pattern), reverse=True) if os.path.isfile(p)), "")


def parse_list2(text):
    """`ldconsole list2`: index,title,window,window,running,pid,vbox pid,width,height,dpi."""
    out = []
    for line in text.splitlines():
        parts = line.strip().rsplit(",", 8)            # a title may contain commas
        if len(parts) != 9 or "," not in parts[0]:
            continue
        index, title = parts[0].split(",", 1)
        if not index.isdigit() or int(index) >= 99999:  # 99999 = LDPlayer's own window
            continue
        try:
            w, h, dpi = (int(v) for v in parts[6:9])
        except ValueError:
            continue
        out.append({"index": int(index), "name": title, "running": parts[3] == "1", "w": w, "h": h, "dpi": dpi})
    return out


ADB_LOST = re.compile(r"^(error|adb(\.exe)?): .*(not found|offline|no devices|unauthorized|closed|protocol fault|"
                      r"cannot connect|connection reset).*", re.M)
ADB_KEY = re.compile(rb'("basicSettings\.adbDebug"\s*:\s*)(\d+|true|false)')


def ld_config(folder, index):
    """LDPlayer's settings file of one copy, or "" if it is somewhere else."""
    path = os.path.join(folder, "vms", "config", f"leidian{index}.config")
    return path if os.path.isfile(path) else ""


def adb_setting(path):
    """0 = off (also when it was never set), 1 = local connection, 2 = remote connection."""
    with open(path, "rb") as fh:
        m = ADB_KEY.search(fh.read())
    value = m.group(2) if m else b"0"
    return int(value) if value.isdigit() else int(value == b"true")


def turn_on_adb(path):
    """Changes only that one setting. The original is kept next to it. LDPlayer must be closed."""
    with open(path, "rb") as fh:
        old = fh.read()
    new, n = ADB_KEY.subn(rb"\g<1>1", old, count=1)
    if not n:
        at = old.find(b"{") + 1
        if not at:
            raise DeviceError("LDPlayer's settings file could not be read, so ADB could not be turned on.")
        comma = b"" if old[at:].strip() == b"}" else b","
        new = old[:at] + b'\n    "basicSettings.adbDebug": 1' + comma + old[at:]
    if not os.path.exists(path + ".before-macro"):
        shutil.copyfile(path, path + ".before-macro")
    with open(path + ".new", "wb") as fh:
        fh.write(new)
    os.replace(path + ".new", path)


def adb_devices(adb, state="device"):
    out = _run([adb, "devices"]).stdout
    return [ln.split("\t")[0] for ln in out.splitlines()[1:] if ln.rstrip().endswith("\t" + state)]


def discover(adb="", ld_dir="", probe=False):
    """All emulators: every LDPlayer instance (also stopped ones) plus anything else on ADB."""
    adb = find_adb(adb, ld_dir)
    folder = ld_folder(ld_dir)
    found, used = [], set()
    if adb and probe:
        for ports in OTHER_PORTS.values():
            for port in ports:
                try:
                    _run([adb, "connect", f"127.0.0.1:{port}"], timeout=3)
                except DeviceError:
                    pass
    online = []
    if adb:
        try:
            online = adb_devices(adb)
        except DeviceError as e:
            log.warning("ADB: %s", e)
    if folder:
        for r in ld_list(folder):
            names = [f"emulator-{5554 + 2 * r['index']}", f"127.0.0.1:{5555 + 2 * r['index']}"]
            serial = next((n for n in names if n in online and r["running"]), names[0])
            if r["running"]:                             # else another emulator, like BlueStacks, has these names
                used.update(names)
            found.append({"id": f"ld{r['index']}", "kind": "LDPlayer", "serial": serial, "ld_index": r["index"],
                          "name": r["name"], "online": r["running"] and serial in online, "running": r["running"],
                          "size": [r["w"], r["h"], r["dpi"]]})
    for serial in online:
        m = re.fullmatch(r"emulator-(\d+)", serial)      # ADB can list one emulator under two names
        address = f"127.0.0.1:{int(m.group(1)) + 1}" if m else serial
        if serial not in used and (address == serial or address not in online):
            found.append({"id": re.sub(r"\W", "_", address), "kind": "Android", "serial": serial, "ld_index": None,
                          "name": serial, "online": True, "running": True, "size": None})
    return found


class Direct:
    """Talks to the running ADB server itself. Starting adb.exe for every tap and picture costs much more time than
    the tap does. None when the server cannot be reached, then adb.exe is used, which also starts the server."""

    def __init__(self, port=5037):
        self.port, self.rest = port, 0.0                 # rest: do not try before this time

    def ask(self, serial, service, timeout, instead=None):
        """What the service answers. instead(): gets the answer another way, once Android has the command."""
        if time.monotonic() < self.rest:
            return None
        begun = False
        try:
            line_in = socket.create_connection(("127.0.0.1", self.port), timeout=0.5)
        except OSError:                                  # Windows says "timed out" when nothing listens there
            self.rest = time.monotonic() + 30
            return None
        try:
            with line_in as s:
                s.settimeout(timeout)
                for words in (f"host:transport:{serial}", service):
                    line = words.encode()
                    s.sendall(b"%04x" % len(line) + line)
                    if self._exactly(s, 4) != b"OKAY":
                        why = self._exactly(s, int(self._exactly(s, 4), 16)).decode("utf-8", "replace")
                        raise DeviceError(f"The connection to {serial} was lost ({why}).")
                begun, out = True, bytearray()
                if instead:
                    return instead()
                while True:
                    part = s.recv(1 << 20)
                    if not part:
                        return bytes(out)
                    out += part
        except TimeoutError as e:
            raise DeviceError("The emulator did not answer in time") from e
        except (OSError, ValueError) as e:               # no server, or it went away: adb.exe says what is wrong
            if begun:                                    # Android has it already, and nothing may be tapped twice
                raise DeviceError(f"The connection to {serial} was lost ({e}).") from e
            self.rest = time.monotonic() + 30
            return None

    @staticmethod
    def _exactly(s, n):
        out = b""
        while len(out) < n:
            part = s.recv(n - len(out))
            if not part:
                raise ConnectionResetError
            out += part
        return out


class Picture:
    """Lets Android send its screen over the emulator's own network to a port that only this PC can reach. ADB carries
    the 6 MB in many small pieces, which can take longer than taking the picture. Both ways are tried a few times and
    the faster one stays."""
    TRIES = 4

    def __init__(self):
        self.line, self.host, self.off = None, None, False
        self.took = {"net": [], "adb": []}

    def turn(self):
        """Which way the next picture takes."""
        if self.off:
            return "adb"
        few = min(self.took, key=lambda k: len(self.took[k]))
        if len(self.took[few]) < self.TRIES:
            return few
        return min(self.took, key=lambda k: sorted(self.took[k])[len(self.took[k]) // 2])

    def note(self, way, seconds):
        self.took[way] = [*self.took[way], seconds][-9:]

    def take(self, dev):
        """The raw picture, or None when this way does not work here. Then it is not tried again."""
        try:
            if not self.line:
                m = re.search(r"\binet (\d+\.\d+\.\d+)\.\d+/24\b", dev.shell("ip addr"))
                if not m:
                    raise OSError("no network")
                self.host = m.group(1) + ".2"            # the emulator's name for this PC
                self.line = socket.create_server(("127.0.0.1", 0))
                self.line.settimeout(2.5)
            command = f"exec:screencap | nc -w 2 {self.host} {self.line.getsockname()[1]}"
            raw = dev.direct.ask(dev.serial, command, 5, self._receive)
            if raw and len(raw) > 16 and len(raw) - 4 * int.from_bytes(raw[:4], "little") * int.from_bytes(raw[4:8], "little") in (12, 16):
                return raw
        except (OSError, DeviceError) as e:
            log.debug("Pictures over the network do not work here: %s", e)
        self.close()
        return None

    def _receive(self):
        s, _ = self.line.accept()
        with s:
            s.settimeout(3)
            out = bytearray()
            while part := s.recv(1 << 20):
                out += part
        return bytes(out)

    def __str__(self):
        """For the log: the usual seconds of each way."""
        usual = {k: sorted(v)[len(v) // 2] for k, v in self.took.items() if v}
        return " (" + ", ".join(f"{k} {v:.2f}" for k, v in usual.items()) + (", no network" if self.off else "") + ")"

    def close(self):
        self.off = True
        if self.line:
            self.line.close()
            self.line = None


class Device:
    direct = Direct()
    _across = False                                      # the last pinch was side by side, not from corner to corner
    gentle = False                                       # the fingers move slower, for when the game missed one of them
    _slow = False                                        # pinch with sendevent, because the quick way does not work here

    def __init__(self, serial, adb="", ld_dir="", ld_index=None):
        self.adb = find_adb(adb, ld_dir)
        self.serial = serial
        self.ld_dir, self.ld_index = ld_folder(ld_dir), ld_index
        if not self.adb:
            raise DeviceError("adb.exe was not found. Set your emulator's adb.exe or your LDPlayer folder on the Emulators page.")
        self._pinch, self._offline, self._touch, self._sent = None, 0, {}, set()
        self._picture = Picture()

    def picture_ways(self):
        return str(self._picture)

    # --- basics
    def _cmd(self, *args, timeout=15, text=True):
        return _run([self.adb, "-s", self.serial, *args], timeout, text)

    def shell(self, command, timeout=15):
        out = self.direct.ask(self.serial, "shell:" + command, timeout)
        if out is not None:
            return out.decode("utf-8", "replace").replace("\r\n", "\n")
        p = self._cmd("shell", command, timeout=timeout)
        lost = ADB_LOST.search(p.stderr) if p.returncode else None      # not "monkey: not found" from Android itself
        if lost:
            raise DeviceError(f"The connection to {self.serial} was lost ({lost.group(0).strip()}).")
        return p.stdout + p.stderr

    def _ld(self, *args):
        return _run([os.path.join(self.ld_dir, "ldconsole.exe"), *args, "--index", str(self.ld_index)])

    def _closed(self):
        """LDPlayer itself says that this copy is not open. False when that is not known."""
        if self.ld_index is None or not self.ld_dir:
            return False
        try:
            return any(r["index"] == self.ld_index and not r["running"] for r in ld_list(self.ld_dir))
        except DeviceError:
            return False

    def _running(self):
        return any(r["running"] and r["index"] == self.ld_index for r in ld_list(self.ld_dir))

    def launch(self, restart=False):
        """Gets this LDPlayer copy open with ADB on. Returns what it did and how many seconds that can take, or
        None when it is not an LDPlayer or its folder is unknown."""
        if self.ld_index is None or not self.ld_dir:
            return None
        path, running = ld_config(self.ld_dir, self.ld_index), self._running()
        off = bool(path) and adb_setting(path) == 0      # LDPlayer 14 can come with ADB off and the setting hidden
        if off or restart:
            if running:
                self._ld("quit")
                for _ in range(30):
                    time.sleep(1)
                    if not self._running():
                        break
                else:
                    raise DeviceError("LDPlayer needs a restart, but it did not close. Close it yourself, then press Start.")
                time.sleep(2)                            # it saves its settings while closing
            if off:
                try:
                    turn_on_adb(path)
                except OSError as e:
                    if running:
                        self._ld("launch")
                    raise DeviceError("The macro may not change LDPlayer's settings. Turn on ADB debugging yourself in LDPlayer: "
                                      "Settings > Other settings > ADB debugging > Open local connection. Then press Start.") from e
            self._ld("launch")
            return ("Turned on ADB in LDPlayer, which needs a restart" if off else
                    "Restarting LDPlayer once, because it does not answer"), 180
        if running:
            return "Connecting to LDPlayer", 45
        self._ld("launch")
        return "Opening LDPlayer", 150

    def report(self):
        """What the macro can see, for the log, when it cannot connect."""
        path = ld_config(self.ld_dir, self.ld_index) if self.ld_dir and self.ld_index is not None else ""
        try:
            copies = ld_list(self.ld_dir) if self.ld_dir else []
            seen = _run([self.adb, "devices"]).stdout.split("\n", 1)[-1].split()
        except (DeviceError, OSError) as e:
            copies, seen = [], [str(e)]
        return (f"LDPlayer folder: {self.ld_dir or 'not found'}. Copy {self.ld_index}, open: "
                f"{[r['index'] for r in copies if r['running']]}. ADB setting: {adb_setting(path) if path else 'not found'}. "
                f"ADB sees: {' '.join(seen) or 'nothing'}")

    def booted(self):
        return self.shell("getprop sys.boot_completed").strip() == "1"

    def connect(self):
        names = [self.serial]
        if self.ld_index is not None:                    # LDPlayer shows up under one of two names
            names += [f"emulator-{5554 + 2 * self.ld_index}", f"127.0.0.1:{5555 + 2 * self.ld_index}"]

        if self._closed():
            raise DeviceError("LDPlayer is closed.")     # another emulator can answer under the same name

        def ready():
            online = adb_devices(self.adb)
            found = next((n for n in names if n in online), None)
            if found:
                self.serial, self._offline = found, 0
                self._touch, self._sent = {}, set()      # it may have been restarted
                self._picture.close()
                self._picture = Picture()
            return bool(found)
        if ready():
            return
        for n in names:
            if ":" in n:
                _run([self.adb, "connect", n], timeout=8)
        if ready():
            return
        lists = {state: set(names) & set(adb_devices(self.adb, state)) for state in ("offline", "unauthorized")}
        if lists["unauthorized"]:
            raise DeviceError("LDPlayer is asking for permission. Look inside LDPlayer for 'Allow USB debugging?', tick "
                              "'Always allow' and tap Allow. Then press Start.")
        if not lists["offline"]:
            if self.ld_index is None:
                raise DeviceError(f"{self.serial} is not connected. Start the emulator and turn on ADB debugging in its settings.")
            if self.ld_dir and not self._running():
                raise DeviceError("LDPlayer is closed. Open it first.")
            raise DeviceError("LDPlayer does not answer on ADB. Close every LDPlayer window (also LDPlayer 9 if you have it), "
                              "then press Start and the macro opens it again.")
        # Seen but "offline": it is still starting, or USB debugging is off inside Android. LDPlayer 14 is known for this.
        self._offline += 1
        self._usb_debugging()
        _run([self.adb, "reconnect", "offline"], timeout=8)
        if self._offline == 3 and not adb_devices(self.adb):     # never while another copy is connected
            _run([self.adb, "kill-server"])
            _run([self.adb, "start-server"], timeout=20)
        time.sleep(1)
        if not ready():
            raise DeviceError("LDPlayer is open but does not accept commands. Turn on USB debugging in LDPlayer's Settings > "
                              "System > Developer options, then press Start.")

    def _usb_debugging(self):
        """Turns on USB debugging inside Android with LDPlayer's own ld.exe, which works without ADB."""
        ld = os.path.join(self.ld_dir, "ld.exe")
        if self.ld_index is None or not os.path.isfile(ld):
            return
        for name in ("development_settings_enabled", "adb_enabled"):
            try:
                _run([ld, "-s", str(self.ld_index), "settings", "put", "global", name, "1"], timeout=8)
            except DeviceError:
                return

    def screenshot(self):
        """The screen as a BGR picture."""
        way, begin = self._picture.turn(), time.perf_counter()
        raw = self._picture.take(self) if way == "net" else None
        if not raw:
            way, begin = "adb", time.perf_counter()
            raw = self.direct.ask(self.serial, "exec:screencap", 20)
        if not raw:
            raw = self._cmd("exec-out", "screencap", timeout=20, text=False).stdout
        if len(raw) > 16:
            w, h = struct.unpack("<II", raw[:8])
            head = len(raw) - w * h * 4
            if 0 < w < 10000 and 0 < h < 10000 and head in (12, 16):
                self._picture.note(way, time.perf_counter() - begin)
                img = np.frombuffer(raw, np.uint8, offset=head).reshape(h, w, 4)
                return cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
        p = self._cmd("exec-out", "screencap", "-p", timeout=20, text=False)
        png = p.stdout[max(0, p.stdout.find(b"\x89PNG")):]    # newer Android can print a warning first
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
        if img is None:
            raise DeviceError("Could not take a screenshot. Is the emulator running?")
        return img

    # --- input
    def tap(self, x, y):
        self.shell(f"input tap {int(x)} {int(y)}")

    def swipe(self, a, b, ms=500):
        self.shell(f"input swipe {int(a[0])} {int(a[1])} {int(b[0])} {int(b[1])} {int(ms)}")

    def write(self, text):
        """Types into the text field that is open, in place of what is there."""
        self.shell("input keyevent 123" + " 67" * 20)
        self.shell("input text " + re.sub(r"[^A-Za-z0-9 ]", "", text).replace(" ", "%s"))
        self.shell("input keyevent 66")

    def back(self):
        self.shell("input keyevent 4")

    def zoom_in(self):
        return self.zoom_out(1, inward=False)

    def other_zoom(self):
        """The gesture was sent but the game did not react: use another way from now on. False = none left."""
        if not self._slow:
            self._slow, self._pinch = True, None
            return True
        self._dead = getattr(self, "_dead", set()) | {self._pinch}
        self._pinch = None
        if {"adb", "root"} | ({"ld"} if self._ld_exe() else set()) <= self._dead:
            self._dead, self._slow = set(), False
            return False
        return True

    def zoom_out(self, times=2, inward=True):
        """Two-finger pinch. Android may block ADB from the touch panel, so LDPlayer's own ld.exe and the
        emulator's root are tried too. Returns False when none of them works."""
        dead = getattr(self, "_dead", ())
        ways = [self._pinch] if self._pinch else [w for w in ("adb", "ld", "root")
                                                  if w not in dead and (w != "ld" or self._ld_exe())]
        for way in ways:
            try:
                touch = self._touch.get(way)
                if not touch:
                    said = self._as(way, "getevent -pl")
                    touch = parse_touch(said)
                    getattr(self, "log", log).debug("Touch panel: %s. %s", touch, " ".join(re.findall(r"add device.*|ABS_MT_\w+|max \d+", said))[:900])
                if not touch:
                    continue
                self._touch[way] = touch
                for i in range(times):
                    self._across = not self._across      # when one of the two does not work, the next one can
                    script = self._pinch_file(touch, inward)
                    if i:
                        time.sleep(0.1)
                    if self._as(way, f"sh {script}").strip():      # it only prints when something went wrong
                        break
                else:
                    time.sleep(0.25)                     # the view still moves a little
                    self._pinch = way
                    return True
            except DeviceError:
                if way == "adb":
                    raise
        self._pinch = None
        return False

    def _pinch_file(self, touch, inward):
        """Puts the gesture into a file inside Android, once, so that later it is only started. Returns its name."""
        name = PINCH_FILE.format("out" if inward else "in", "across" if self._across else "corners", "-slow" if self._slow else "-gentle" if self.gentle else "")
        if (name, touch) not in self._sent:
            if not self._slow:
                bits = self.shell("od -An -tx1 -j4 -N1 /system/bin/cat").strip()     # 01 = 32-bit, 02 = 64-bit
                if bits not in ("01", "02") or self.shell(quick_pinch(name, *touch, wide=bits == "02", inward=inward, across=self._across, gentle=self.gentle) + " 2>&1").strip():
                    self._slow = True                    # an Android without these tools
                    return self._pinch_file(touch, inward)
            else:
                self.shell(f"echo '{pinch_script(*touch, inward=inward, across=self._across)}' > {name}")
            self._sent.add((name, touch))
        return name

    def _ld_exe(self):
        ld = os.path.join(self.ld_dir or "", "ld.exe")
        return ld if self.ld_dir and self.ld_index is not None and os.path.isfile(ld) else None

    def _as(self, way, command):
        """Runs a command in Android through ADB, through ld.exe or as root."""
        if way == "ld":
            p = _run([self._ld_exe(), "-s", str(self.ld_index), *command.split()], timeout=20)
            return p.stdout + p.stderr
        return self.shell((f"su 0 {command}" if way == "root" else command) + " 2>&1", timeout=20)

    # --- the game
    def game_in_front(self):
        out = self.shell("dumpsys activity activities | grep -E 'ResumedActivity' | head -n 3")
        return PACKAGE in out

    def other_app(self):
        """True only when Android clearly says that another app is in front, like Google Play's payment window."""
        out = self.shell("dumpsys activity activities | grep -E 'ResumedActivity' | head -n 3")
        return "/" in out and PACKAGE not in out

    def start_game(self):
        out = self.shell(f"monkey -p {PACKAGE} -c android.intent.category.LAUNCHER 1")
        if "injected: 1" in out:
            return
        if "package:" not in self.shell(f"pm path {PACKAGE}"):
            raise DeviceError("Clash of Clans is not installed in this LDPlayer copy.")
        name = (self.shell(f"cmd package resolve-activity --brief {PACKAGE}").split() or [""])[-1]
        if "/" in name:                                  # an Android without the monkey tool
            self.shell(f"am start -n {name}")

    def stop_game(self):
        self.shell(f"am force-stop {PACKAGE}")

    def open_link(self, url):
        self.shell(f"am start -a android.intent.action.VIEW -d '{url}' {PACKAGE}")

    def size(self):
        m = re.findall(r"(\d+)x(\d+)", self.shell("wm size"))
        return tuple(int(v) for v in m[-1]) if m else None

    def set_resolution(self, w, h, dpi):
        """LDPlayer keeps its size in its own settings and must restart; others change right away."""
        if self.ld_index is not None and self.ld_dir:
            ld = os.path.join(self.ld_dir, "ldconsole.exe")
            _run([ld, "quit", "--index", str(self.ld_index)])
            for _ in range(30):                          # while it is still open, it ignores the new size
                time.sleep(1)
                if not self._running():
                    break
            time.sleep(2)
            _run([ld, "modify", "--index", str(self.ld_index), "--resolution", f"{w},{h},{dpi}"])
            _run([ld, "launch", "--index", str(self.ld_index)])
            return "LDPlayer is restarting with the new size."
        self.shell(f"wm size {h}x{w}" if (self.size() or (w, h))[0] < (self.size() or (w, h))[1] else f"wm size {w}x{h}")
        self.shell(f"wm density {dpi}")
        return "Resolution changed."


PINCH_FILE = "/data/local/tmp/pinch-{}-{}{}.sh"


def parse_touch(text):
    """(device, max x, max y) of the first multi-touch screen in `getevent -pl`."""
    dev = mx = my = None
    for line in text.splitlines():
        if "add device" in line:
            dev, mx, my = line.split(":", 1)[1].strip(), None, None
        m = re.search(r"max (\d+)", line)
        if m and "ABS_MT_POSITION_X" in line:
            mx = int(m.group(1))
        if m and "ABS_MT_POSITION_Y" in line:
            my = int(m.group(1))
        if dev and mx and my:
            return dev, mx, my
    return None


def pinch_steps(mx, my, steps, inward, across=False, gentle=False):
    """Two fingers moving to the middle, step by step: [([(type, code, value), ...], seconds to wait), ...]. The touch
    panel can be rotated against the screen; a pinch through the centre zooms out either way. Further out than 0.24, a
    finger would land on the troop bar or the Next button. across = side by side in the middle of the screen, else from
    corner to corner. The fingers land one after the other and rest before they leave: when the game misses the second
    finger, or one leaves while moving, the view is dragged away instead of zoomed. gentle = slower, for the next try.
    Each finger also says how hard it presses and how big it is: on a panel that knows pressure, Android takes a finger
    without any for one that only hovers, and the second finger has none until something else gave it one."""
    first, second, each, rest = (0.12, 0.15, 0.03, 0.3) if gentle else (0.04, 0.06, 0.01, 0.15)
    def at(sign, i):
        d = sign * (0.24 - 0.19 * (i if inward else steps - i) / steps)
        return [(3, 53, int(mx * (0.5 + d * (not across or mx >= my)))), (3, 54, int(my * (0.5 + d * (not across or mx < my))))]
    press = [(3, 58, 60), (3, 48, 6)]                    # a panel without these ignores them
    out = [([(3, 47, 0), (3, 57, 700), *at(-1, 0), *press, (1, 330, 1), (0, 0, 0)], first),
           ([(3, 47, 1), (3, 57, 701), *at(1, 0), *press, (0, 0, 0)], second)]
    out += [([(3, 47, 0), *at(-1, i), (3, 47, 1), *at(1, i), (0, 0, 0)], each if i < steps else rest) for i in range(1, steps + 1)]
    return [*out, ([(3, 47, 1), (3, 57, -1), (0, 0, 0)], 0.01), ([(3, 47, 0), (3, 57, -1), (1, 330, 0), (0, 0, 0)], 0)]


def pinch_script(dev, mx, my, steps=9, inward=True, across=False):
    """One `sendevent` for each value. Works everywhere, but it took 3 seconds on a real PC, more like a drag than a pinch."""
    return "; ".join(f"sendevent {dev} {t} {c} {v}" for step, _ in pinch_steps(mx, my, steps, inward, across) for t, c, v in step)


def quick_pinch(name, dev, mx, my, wide=True, steps=9, inward=True, across=False, gentle=False):
    """The command that prepares a pinch in Android: each step is one small file, and the touch panel is opened only once,
    because opening and closing it is what takes the time. wide = 64-bit Android, where the time in front of each value takes 16 bytes instead of 8."""
    parts, play = [], []
    for i, (step, wait) in enumerate(pinch_steps(mx, my, steps, inward, across, gentle)):
        data = b"".join(struct.pack("<qqHHi" if wide else "<iiHHi", 0, 0, t, c, v) for t, c, v in step)
        parts.append(f"echo {base64.b64encode(data).decode()} | base64 -d > {name}.{i}")
        play.append(f"cat {name}.{i} >&3" + (f"; sleep {wait}" if wait else ""))
    return f"({'; '.join(parts)}; echo 'exec 3> {dev}; {'; '.join(play)}' > {name})"
