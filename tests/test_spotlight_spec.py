"""The spotlight spec's checks: a good spec passes untouched, a bad one is refused by name and never crashes."""
from __future__ import annotations

import copy
import io

import pytest

from webcompanion import shared, spotlight

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (400).to_bytes(4, "big") + (200).to_bytes(4, "big"))
SPEC = {"title": "Shop", "screens": [
    {"id": "a", "image": "a.png", "crop": [100, 50, 200, 100], "steps": [
        {"title": "One", "box": [110, 60, 20, 20], "asks": [{"id": "q", "options": ["x", "y"], "kind": "choice"}]},
        {"title": "Two", "boxes": [[110, 60, 20, 20]],
         "notes": [{"title": "n", "box": [120, 70, 10, 10], "also": [[130, 80, 5, 5]], "ask": {"id": "r"}}]}]},
    {"id": "b", "html": "<p>x</p>", "phase": "today", "steps": [{"title": "T", "focus": "p"}]},
    {"id": "c", "html_file": "c.html", "steps": [{"title": "T", "notes": [{"title": "n", "focus": "p"}]}]}]}
WRONG = [None, 5, "x", "", [], {}, [[]], [5], ["x"], {"x": 1}, True, "a\0b"]


@pytest.fixture
def base(tmp_path):
    (tmp_path / "a.png").write_bytes(PNG)
    (tmp_path / "c.html").write_text("<p>Ώρα</p>", encoding="utf-8")
    return tmp_path


def _places(v, at=()):
    yield at
    for k, x in (v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()):
        yield from _places(x, at + (k,))


def test_a_malformed_spec_is_refused_never_a_crash(base):
    crashed = []
    for at in _places(SPEC):
        for v in WRONG:
            spec = copy.deepcopy(SPEC)
            if at:
                holder = spec
                for k in at[:-1]:
                    holder = holder[k]
                holder[at[-1]] = copy.deepcopy(v)
            else:
                spec = v
            try:
                spotlight.normalize(spec, base, embed=False)
            except spotlight.SpecError:
                pass
            except Exception as e:  # noqa: BLE001 - the point of the test
                crashed.append(f"{'.'.join(map(str, at))} = {v!r}: {e!r}")
    assert not crashed, "\n".join(crashed[:20])


def test_a_good_spec_is_left_as_it_was_and_checks_the_same_twice(base):
    spec = copy.deepcopy(SPEC)
    first = spotlight.normalize(spec, base, embed=False)
    assert spec == SPEC
    assert spotlight.normalize(spec, base, embed=False) == first
    note = first["screens"][0]["steps"][1]["notes"][0]
    assert (note["box"], note["also"]) == ([20, 20, 10, 10], [[30, 30, 5, 5]])
    assert first["screens"][2]["html"] == "<p>Ώρα</p>"


def test_a_missing_page_file_is_refused_by_name(base):
    spec = copy.deepcopy(SPEC)
    spec["screens"][2]["html_file"] = "gone.html"
    with pytest.raises(spotlight.SpecError, match="gone.html"):
        spotlight.normalize(spec, base, embed=False)


@pytest.mark.parametrize("data", [PNG[:18], b"\xff\xd8\xff", b"\xff\xd8\xff\xc0\x00\x11", b"\xff\xd8\xff\xe0\x00"])
def test_a_cut_short_image_is_refused(base, data):
    with pytest.raises(spotlight.SpecError):
        spotlight.image_size(data)


def test_an_image_whose_inside_is_damaged_cannot_be_cut(base):
    pytest.importorskip("PIL")
    with pytest.raises(spotlight.SpecError, match="cannot be read"):
        spotlight.normalize(copy.deepcopy(SPEC), base, embed=True)


def test_a_jpeg_with_padding_before_its_size_is_measured():
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (30, 20)).save(buf, "JPEG")
    data = buf.getvalue()
    at = data.index(b"\xff\xc0")
    assert spotlight.image_size(data[:at] + b"\xff\xff\xff" + data[at:]) == (30, 20)


def test_two_greek_titles_are_two_spotlights():
    ids = {spotlight.slug(t) for t in ("Καλάθι", "Πληρωμή")}
    assert len(ids) == 2 and all(i.startswith("spotlight-") for i in ids)
    assert spotlight.slug("Shop: the cart") == "Shop-the-cart"


def test_a_name_no_file_can_have_is_not_found():
    with pytest.raises(FileNotFoundError):
        shared.static_path("vz.css\0")
