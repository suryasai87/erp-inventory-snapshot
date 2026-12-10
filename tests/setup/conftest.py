from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.pop("DATABRICKS_HOST", None)


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT
