from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT / ".pydeps"), str(ROOT / "backend"), str(ROOT / "backend" / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import pytest

from support import Env, setup_couple


@pytest.fixture
def env():
    return Env("case")


@pytest.fixture
def couple(env):
    return setup_couple(env)
