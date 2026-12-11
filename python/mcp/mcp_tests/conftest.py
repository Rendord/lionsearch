from __future__ import annotations

from collections.abc import Iterator

import pytest

from .fake_brave import FakeBrave

KEY = "BSAtest-secret-key-0123456789"


@pytest.fixture
def key() -> str:
    return KEY


@pytest.fixture
def brave() -> Iterator[FakeBrave]:
    b = FakeBrave(KEY).start()
    yield b
    b.stop()
