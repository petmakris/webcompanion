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


def test_a_failed_or_chatty_tool_gives_nothing(tmp_path):
    tool = tmp_path / "dd"
    for script in ("echo https://webcompanion.example.org; exit 1",
                   "echo http 404 not found",
                   "echo https://webcompanion.example.org; echo a warning",
                   "printf '\\377\\376'"):
        tool.write_text("#!/bin/sh\n" + script + "\n")
        tool.chmod(0o755)
        assert devdomains.webcompanion_url(str(tool)) == "", script
