"""Everything that touches the emulator: screenshots, taps, swipes, pinch, app start/stop.

ADB talks to Android directly, so the PC mouse and keyboard stay free.
"""

import logging
import os
import re
import shutil
import struct
import subprocess
import time

import cv2
import numpy as np

log = logging.getLogger("coc")

PACKAGE = "com.supercell.clashofclans"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # Windows only: no console flashes

LD_FOLDERS = [rf"{d}:\{p}" for d in "CDEF" for p in (
    r"LDPlayer\LDPlayer9", r"LDPlayer9", r"Program Files\LDPlayer\LDPlayer9",
    r"LDPlayer\LDPlayer14", r"LDPlayer\LDPlayer4.0", r"LDPlayer\LDPlayer64")]
# Used only for "Find emulators": the usual ADB addresses of other emulators.
OTHER_PORTS = {"BlueStacks": [5555, 5565, 5575], "MuMu": [7555, 16384, 16416], "Nox": [62001, 62025],
               "MEmu": [21503, 21513]}


class DeviceError(Exception):
    """The emulator is not reachable or refused a command."""


def _run(cmd, timeout=15, text=True):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                           **({"text": True, "encoding": "utf-8", "errors": "replace"} if text else {}))
    except FileNotFoundError as e:
        raise DeviceError(f"Program not found: {cmd[0]}") from e
    except subprocess.TimeoutExpired as e:
        raise DeviceError("The emulator did not answer in time") from e
    return p


def ld_folder(preferred=""):
    """The LDPlayer folder: the one from Settings, a usual place, or the Windows registry."""
    for d in [preferred, *LD_FOLDERS]:
        if d and os.path.isfile(os.path.join(d, "ldconsole.exe")):
            return d
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for key in (r"Software\XuanZhi\LDPlayer9", r"Software\XuanZhi\LDPlayer"):
                try:
                    with winreg.OpenKey(root, key) as k:
                        d = winreg.QueryValueEx(k, "InstallDir")[0]
                    if os.path.isfile(os.path.join(d, "ldconsole.exe")):
                        return d
                except OSError:
                    continue
    except ImportError:
        pass
    return ""


def find_adb(preferred="", ld_dir=""):
    folder = ld_folder(ld_dir)
    for p in (preferred, os.path.join(folder, "adb.exe") if folder else "", shutil.which("adb") or ""):
        if p and os.path.isfile(p):
            return p
    return ""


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


def adb_devices(adb):
    out = _run([adb, "devices"]).stdout
    return [ln.split("\t")[0] for ln in out.splitlines()[1:] if ln.endswith("\tdevice")]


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
        rows = parse_list2(_run([os.path.join(folder, "ldconsole.exe"), "list2"]).stdout)
        for r in rows:
            names = [f"emulator-{5554 + 2 * r['index']}", f"127.0.0.1:{5555 + 2 * r['index']}"]
            serial = next((n for n in names if n in online), names[0])
            used.update(names)
            found.append({"id": f"ld{r['index']}", "kind": "LDPlayer", "serial": serial, "ld_index": r["index"],
                          "name": r["name"], "online": serial in online, "running": r["running"],
                          "size": [r["w"], r["h"], r["dpi"]]})
    for serial in online:
        if serial not in used:
            found.append({"id": re.sub(r"\W", "_", serial), "kind": "Android", "serial": serial, "ld_index": None,
                          "name": serial, "online": True, "running": True, "size": None})
    return found


class Device:
    def __init__(self, serial, adb="", ld_dir="", ld_index=None):
        self.adb = find_adb(adb, ld_dir)
        self.serial = serial
        self.ld_dir, self.ld_index = ld_folder(ld_dir), ld_index
        if not self.adb:
            raise DeviceError("adb.exe was not found. Set your LDPlayer folder on the Emulators page.")
        self._touch = None

    # --- basics
    def _cmd(self, *args, timeout=15, text=True):
        return _run([self.adb, "-s", self.serial, *args], timeout, text)

    def shell(self, command, timeout=15):
        p = self._cmd("shell", command, timeout=timeout)
        if p.returncode and ("not found" in p.stderr or "offline" in p.stderr or "no devices" in p.stderr):
            raise DeviceError(f"{self.serial} is not connected")
        return p.stdout + p.stderr

    def launch(self):
        """Opens this LDPlayer copy. False when it is not an LDPlayer or its folder is unknown."""
        if self.ld_index is None or not self.ld_dir:
            return False
        _run([os.path.join(self.ld_dir, "ldconsole.exe"), "launch", "--index", str(self.ld_index)])
        return True

    def booted(self):
        return self.shell("getprop sys.boot_completed").strip() == "1"

    def connect(self):
        online = adb_devices(self.adb)
        if self.serial in online:
            return
        if self.ld_index is not None:                    # LDPlayer shows up under one of two names
            names = (f"emulator-{5554 + 2 * self.ld_index}", f"127.0.0.1:{5555 + 2 * self.ld_index}")
            other = next((n for n in names if n in online), None)
            if other:
                self.serial = other
                return
        if ":" in self.serial:
            _run([self.adb, "connect", self.serial], timeout=8)
        if self.serial not in adb_devices(self.adb):
            raise DeviceError(f"{self.serial} is not connected. Start the emulator and turn on ADB debugging "
                              "(LDPlayer: Settings > Other settings > ADB debugging).")

    def screenshot(self):
        """The screen as a BGR picture."""
        p = self._cmd("exec-out", "screencap", timeout=20, text=False)
        raw = p.stdout
        if len(raw) > 16:
            w, h = struct.unpack("<II", raw[:8])
            head = len(raw) - w * h * 4
            if 0 < w < 10000 and 0 < h < 10000 and head in (12, 16):
                img = np.frombuffer(raw, np.uint8, offset=head).reshape(h, w, 4)
                return cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
        p = self._cmd("exec-out", "screencap", "-p", timeout=20, text=False)
        img = cv2.imdecode(np.frombuffer(p.stdout, np.uint8), cv2.IMREAD_COLOR) if p.stdout else None
        if img is None:
            raise DeviceError("Could not take a screenshot. Is the emulator running?")
        return img

    # --- input
    def tap(self, x, y):
        self.shell(f"input tap {int(x)} {int(y)}")

    def taps(self, points, gap=0.0):
        """Many taps in one ADB call, which is much faster than one call each."""
        for i in range(0, len(points), 12):
            part = [f"input tap {int(x)} {int(y)}" for x, y in points[i:i + 12]]
            self.shell((f"; sleep {gap}; " if gap else "; ").join(part), timeout=40)

    def swipe(self, a, b, ms=500):
        self.shell(f"input swipe {int(a[0])} {int(a[1])} {int(b[0])} {int(b[1])} {int(ms)}")

    def back(self):
        self.shell("input keyevent 4")

    def zoom_out(self, times=2):
        """Two-finger pinch. Returns False where the emulator does not allow it."""
        if self._touch is None:
            self._touch = self._find_touch() or False
        if not self._touch:
            return False
        script = pinch_script(*self._touch)
        for _ in range(times):
            out = self.shell(f"({script}) 2>&1", timeout=30).lower()
            if "denied" in out or "could not" in out or "not found" in out:
                self._touch = False
                return False
            time.sleep(0.25)
        return True

    def _find_touch(self):
        return parse_touch(self.shell("getevent -pl"))

    # --- the game
    def game_in_front(self):
        out = self.shell("dumpsys activity activities | grep -E 'ResumedActivity' | head -n 3")
        return PACKAGE in out

    def start_game(self):
        self.shell(f"monkey -p {PACKAGE} -c android.intent.category.LAUNCHER 1")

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
            time.sleep(4)
            _run([ld, "modify", "--index", str(self.ld_index), "--resolution", f"{w},{h},{dpi}"])
            _run([ld, "launch", "--index", str(self.ld_index)])
            return "LDPlayer is restarting with the new size."
        self.shell(f"wm size {h}x{w}" if (self.size() or (w, h))[0] < (self.size() or (w, h))[1] else f"wm size {w}x{h}")
        self.shell(f"wm density {dpi}")
        return "Resolution changed."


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


def pinch_script(dev, mx, my, steps=9):
    """`sendevent` lines for two fingers moving to the middle. The touch panel can be rotated
    against the screen; a pinch through the centre zooms out either way."""
    ev = []
    for i in range(steps + 1):
        d = 0.30 - 0.25 * i / steps
        for slot, sign in ((0, -1), (1, 1)):
            ev.append((3, 47, slot))
            if i == 0:
                ev.append((3, 57, 700 + slot))
            ev += [(3, 53, int(mx * (0.5 + sign * d))), (3, 54, int(my * (0.5 + sign * d)))]
        if i == 0:
            ev.append((1, 330, 1))
        ev.append((0, 0, 0))
    for slot in (0, 1):
        ev += [(3, 47, slot), (3, 57, -1)]
    ev += [(1, 330, 0), (0, 0, 0)]
    return "; ".join(f"sendevent {dev} {t} {c} {v}" for t, c, v in ev)
