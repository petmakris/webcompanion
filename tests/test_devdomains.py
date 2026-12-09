from webcompanion import devdomains


def test_a_tool_that_prints_an_http_address_gives_it(tmp_path):
    tool = tmp_path / "dd"
    tool.write_text("#!/bin/sh\necho https://webcompanion.mac\n")
    tool.chmod(0o755)
    assert devdomains.webcompanion_url(str(tool)) == "https://webcompanion.mac"


def test_anything_else_gives_nothing(tmp_path):
    tool = tmp_path / "dd"
    tool.write_text("#!/bin/sh\necho not-a-url\n")
    tool.chmod(0o755)
    assert devdomains.webcompanion_url(str(tool)) == ""
    assert devdomains.webcompanion_url(str(tmp_path / "missing")) == ""
