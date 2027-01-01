"""New versions install themselves."""

import os
import random
import threading

import pytest

from cocmacro import update
from cocmacro.update import Updater
from update_server import packed, serve

BIG = random.Random(1).randbytes(3_000_000)
OLD = {"SakuraMacro.exe": b"old program", "_internal/a.dll": b"same", "_internal/big.dll": BIG, "_internal/web/app.js": b"old page",
       "_internal/gone.dll": b"not needed anymore", "data/settings.json": b"mine"}
NEW = {"SakuraMacro.exe": b"new program", "_internal/a.dll": b"same", "_internal/big.dll": BIG, "_internal/web/app.js": b"new page",
       "_internal/web/more.js": b"new file", "data/settings.json": b"not mine", "_internal/../../evil.txt": b"x"}


def files(root):
    out = {}
    for folder, dirs, names in os.walk(root):
        if folder == str(root):
            dirs[:] = [d for d in dirs if d != "update"]
        for n in names:
            with open(os.path.join(folder, n), "rb") as fh:
                out[os.path.relpath(os.path.join(folder, n), root).replace(os.sep, "/")] = fh.read()
    return out


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "SakuraMacro"
    for name, data in OLD.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    srv = serve(packed(NEW), 8)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    u = Updater(str(root), f"http://127.0.0.1:{srv.server_port}/latest")
    u.build = 7
    yield root, srv, u
    srv.shutdown()


def test_update_changes_the_program_but_not_the_settings(world):
    root, srv, u = world
    u.look()
    assert u.view()["new"] == 8
    u.install()
    want = {k: v for k, v in NEW.items() if k != "_internal/../../evil.txt"} | {"data/settings.json": b"mine"}
    assert files(root) == want and u.done == 100
    assert not (root.parent / "evil.txt").exists()
    Updater(str(root), "")
    assert not (root / "update").exists(), "the next start tidies up"


def test_progress_counts_up_inside_one_big_file(world, monkeypatch):
    """Seen on a real PC: it said 0% until the end, because nearly all of the download is one file."""
    root, srv, u = world
    seen = []

    class Watched(Updater):
        def __setattr__(self, k, v):
            if k == "done":
                seen.append(v)
            super().__setattr__(k, v)
    srv.shutdown()
    big = serve(packed({**NEW, "SakuraMacro.exe": os.urandom(2 << 20)}), 9)
    threading.Thread(target=big.serve_forever, daemon=True).start()
    w = Watched(str(root), f"http://127.0.0.1:{big.server_port}/latest")
    w.build = 7
    w.look()
    w.install()
    big.shutdown()
    assert len({v for v in seen if 0 < v < 100}) >= 5 and seen == sorted(seen) and seen[-1] == 100


def test_update_only_loads_what_changed(world, monkeypatch):
    root, srv, u = world
    monkeypatch.setattr(update.io, "BufferedReader", lambda raw, size, real=update.io.BufferedReader: real(raw, 4096))
    u.look()
    u.install()
    assert sum(srv.asked) < 100_000


def test_update_that_fails_half_way_changes_nothing(world, monkeypatch):
    root, srv, u = world
    before, real = files(root), os.replace

    def replace(a, b):
        if b.endswith("more.js"):
            raise OSError("disk full")
        real(a, b)
    monkeypatch.setattr(update.os, "replace", replace)
    monkeypatch.setattr(update.subprocess, "Popen", lambda *a, **k: pytest.fail("started anyway"))
    u.look()
    u._run()
    assert files(root) == before and "nothing was changed" in u.error and not u.state


def test_no_update_to_the_same_or_an_older_version(world):
    root, srv, u = world
    for u.build in (8, 9):
        u.look()
        assert not u.new
    u.api = "http://127.0.0.1:1/latest"                  # no internet
    u.look()
    assert not u.new and not u.looking


def test_running_from_source_never_looks_for_updates():
    u = Updater()
    assert u.view()["build"] == 0 and not u.looking


def test_certificates_do_not_depend_on_the_pc(monkeypatch):
    """Seen on a real PC: Windows did not know GitHub's certificate yet, so the Update button never came."""
    empty = update.ssl.SSLContext(update.ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(update.ssl, "create_default_context", lambda: empty)
    assert len(update.trusted().get_ca_certs()) > 50


def test_window_says_why_it_could_not_look(world):
    root, srv, u = world
    good, u.api = u.api, "http://127.0.0.1:1/latest"
    u.look()
    assert "refused" in u.view()["problem"] and u.view()["looked"]
    u.api = good
    u.look()
    assert not u.view()["problem"] and u.view()["new"] == 8


def test_file_that_windows_keeps_locked_is_left_for_the_end(world, monkeypatch):
    """Seen on a real PC: one library stays locked while the program runs, so the whole update failed."""
    root, srv, u = world
    new = root / "update" / "new" / "_internal"
    started = []
    monkeypatch.setattr(u, "install", lambda: (new.mkdir(parents=True), (new / "base_library.zip").write_bytes(b"new")))
    monkeypatch.setattr(update.subprocess, "Popen", lambda args, **k: started.append(args))
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    monkeypatch.setattr(update.os, "_exit", lambda n: None)
    u.quit = lambda: None
    u._run()
    assert started[0][:3] == ["cmd", "/c", os.path.join("update", "finish.cmd")] and started[0][-1] == "--updated"
    text = (root / "update" / "finish.cmd").read_text()
    assert 'move /y "update\\new\\_internal\\base_library.zip" "_internal\\base_library.zip"' in text
