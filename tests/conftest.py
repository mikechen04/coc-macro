"""Reading text takes nearly all the time of these tests, and the pretend game draws many pictures twice. So every
picture is read once per run. OCR_CACHE=folder also keeps the results for the next run."""

import hashlib
import os
import pickle
import random
import sqlite3

import pytest

from cocmacro import vision

memory, disk, count = {}, None, [0, 0]
if os.environ.get("OCR_CACHE"):
    os.makedirs(os.environ["OCR_CACHE"], exist_ok=True)
    disk = sqlite3.connect(os.path.join(os.environ["OCR_CACHE"], "ocr.db"), timeout=60, check_same_thread=False, isolation_level=None)
    disk.execute("pragma journal_mode=wal")
    disk.execute("create table if not exists t (k text primary key, v blob)")
real = vision.Reader.read


def read(self, img, shrink=1.0):
    k = hashlib.sha1(repr((img.shape, shrink)).encode() + img.tobytes()).hexdigest()
    count[0] += 1
    if k not in memory and disk:
        row = disk.execute("select v from t where k=?", (k,)).fetchone()
        if row:
            memory[k] = row[0]
    if k not in memory:
        count[1] += 1
        memory[k] = pickle.dumps(real(self, img, shrink))
        if disk:
            disk.execute("insert or replace into t values (?, ?)", (k, memory[k]))
    return pickle.loads(memory[k])


vision.Reader.read = read


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"text read from {count[1]} of {count[0]} pictures, the others were known")


@pytest.fixture(autouse=True)
def same_luck():
    """The small random parts of taps and waits are the same in every run."""
    random.seed(7)
