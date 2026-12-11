"""First screen or Whole page (the manifest's `fit` and the toolbar's switch): the build makes whole-image thumbnails
for a tall shot, the layout draws a board as tall as its whole image, and the page carries the switch."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from webcompanion.canvas import canvas

PIL = pytest.importorskip("PIL.Image")
STATIC = Path(canvas.__file__).resolve().parent / "static"


def tall_manifest(tmp: Path, **extra) -> Path:
    PIL.new("RGB", (390, 3000), (200, 220, 240)).save(tmp / "tall.png")
    PIL.new("RGB", (390, 844), (240, 220, 200)).save(tmp / "short.png")
    m = {"title": "T", "id": "t", **extra, "groups": [{"name": "G", "boards": [
        {"number": 1, "title": "Long", "shots": [{"label": "Phone", "file": "tall.png", "viewport": {"width": 390, "height": 844}}]},
        {"number": 2, "title": "Short", "shots": [{"label": "Phone", "file": "short.png", "viewport": {"width": 390, "height": 844}}]}]}]}
    (tmp / "canvas.json").write_text(json.dumps(m))
    return tmp / "canvas.json"


def page_data(page: Path) -> dict:
    import re
    return json.loads(re.search(r'<script type="application/json" id="canvas-data">(.*?)</script>', page.read_text(), re.S).group(1))


def test_a_tall_shot_gets_whole_image_thumbnails_and_a_short_one_none(tmp_path, monkeypatch):
    monkeypatch.setenv("CANVAS_NO_SESSION", "1")
    page = canvas.build(tall_manifest(tmp_path), tmp_path / "out")
    data = page_data(page)
    tall, short = (b["shots"][0] for b in data["groups"][0]["boards"])
    assert tall["cropped"] and len(tall["fullThumbs"]) == 2
    with PIL.open(tmp_path / "out" / tall["fullThumbs"][0]) as im:
        assert im.size == (tall["fullThumbW"], tall["fullThumbH"])
        assert abs(im.size[1] / im.size[0] - 3000 / 390) < 0.05  # the whole image, not its first screen
    assert "fullThumbs" not in short
    assert data["fit"] == "screen"


def test_fit_is_screen_or_page(tmp_path):
    m = json.loads(tall_manifest(tmp_path).read_text())
    assert canvas.check({**m, "fit": "page"}, tmp_path) == []
    assert canvas.check({**m, "fit": "tall"}, tmp_path) == ['fit: "screen" or "page".']


def test_the_page_starts_in_the_manifests_fit_and_offers_the_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("CANVAS_NO_SESSION", "1")
    page = canvas.build(tall_manifest(tmp_path, fit="page"), tmp_path / "out")
    assert page_data(page)["fit"] == "page"
    js = (STATIC / "canvas-chrome.js").read_text() + (STATIC / "canvas-page.js").read_text()
    assert 'data-fit="screen"' in js and 'data-fit="page"' in js
    assert "var whole = (load(FIT_KEY) || DATA.fit || 'screen') === 'page';" in js
    assert '[data-fit="page"] .shot .more { display: none; }' in (STATIC / "canvas.css").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_whole_page_draws_each_board_as_tall_as_its_whole_image():
    script = f"""
    const M = require({json.dumps(str(STATIC / 'canvas-math.js'))});
    const shot = (h) => ({{ label: 'Phone', width: 390, height: h, viewport: {{ width: 390, height: 844 }} }});
    const groups = [{{ boards: [{{ shots: [shot(3000)] }}, {{ shots: [shot(844)] }}] }}];
    const out = {{}};
    for (const whole of [false, true]) {{
      const l = M.layoutCanvas(groups, () => true, {{ height: 400, whole }});
      out[whole] = l.groups[0].boards.map((b) => [Math.round(b.w), Math.round(b.h), Math.round(b.shots[0].h)]);
    }}
    console.log(JSON.stringify(out));
    """
    got = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    w = round(400 * 390 / 844)
    assert got["false"] == [[w, 400, 400], [w, 400, 400]]
    tall = round(400 * 390 / 844 * 3000 / 390)
    assert got["true"] == [[w, tall, tall], [w, 400, 400]]  # same width; the long page runs its full length


def test_the_switch_reads_a_canvas_with_no_shots():
    """A canvas of nodes, a depth outline or a brief has no boards or shots: the toolbar must not read them (1.5.3)."""
    js = (STATIC / "canvas-chrome.js").read_text()
    assert "(D.groups || []).some(function (g) { return (g.boards || []).some(function (b) { return (b.shots || []).some(" in js
