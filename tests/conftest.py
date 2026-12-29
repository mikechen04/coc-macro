import os
import sys

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]

import hashlib  # noqa: E402

import pytest  # noqa: E402

from cocmacro import vision  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def remember_ocr():
    """The pretend game draws identical pictures again and again. Reading each one once saves minutes."""
    real, seen = vision.Reader.read, {}

    def read(self, img):
        k = hashlib.blake2b(img.tobytes() + str(img.shape).encode()).digest()
        if k not in seen:
            seen[k] = real(self, img)
        return list(seen[k])
    vision.Reader.read = read
    yield
    vision.Reader.read = real
