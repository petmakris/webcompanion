"""The version the package reports is the version it is released as."""
from pathlib import Path

import pytest

import webcompanion


def test_the_reported_version_is_the_one_pyproject_declares():
    tomllib = pytest.importorskip("tomllib")  # 3.11+
    data = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert webcompanion.__version__ == data["project"]["version"]
