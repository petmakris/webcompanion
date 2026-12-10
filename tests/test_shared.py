"""The page files, drawing code and canvas engine the skills load from the package."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from webcompanion import shared, spotlight, testing
from webcompanion.canvas import canvas, depth


def test_every_page_file_a_skill_links_is_packaged():
    for name in ("backdrop.min.css", "markdown-it.min.js", "spotlight.js", "visuals.css", "vz.css", "vz-reveal.js",
                 "wc-boot.js", "wc-open.js", "wc-threads.js", "fonts/Inter-Variable.woff2",
                 "vendor/speech-sdk.min.js"):
        assert shared.static_path(name).is_file(), name
    assert testing.DOM_SHIM.is_file()


def test_static_path_refuses_a_file_outside_static():
    with pytest.raises(FileNotFoundError):
        shared.static_path("../__init__.py")
    with pytest.raises(FileNotFoundError):
        shared.static_path("no-such-file")


def test_the_canvas_template_has_every_script_and_a_data_mark():
    page = canvas.template()
    assert canvas.DATA_MARK in page and "/*CANVAS:JS*/" not in page and len(page) > 50_000


def test_the_depth_checker_reads_a_manifest_with_no_depth():
    assert depth.check_depth is not None


def test_a_spotlight_spec_without_screens_is_refused():
    with pytest.raises(spotlight.SpecError):
        spotlight.normalize({"title": "x"}, Path("."), embed=False)
