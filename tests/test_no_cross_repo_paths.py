"""Every tool is its own sandbox: no code names another repository's checkout by path."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAD = re.compile(r"projects/[A-Za-z0-9_.-]+|\$HOME/projects|\$\{HOME\}/projects")
CODE = {".py", ".js", ".mjs", ".sh", ".toml", ".json", ".yml", ".yaml", ".css", ".html"}
SKIP = {".git", ".scratch", "node_modules", "build", "dist", "__pycache__", "docs", ".venv"}


def test_code_names_no_checkout_path():
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in CODE or SKIP & set(p.relative_to(ROOT).parts):
            continue
        if p.name == "test_no_cross_repo_paths.py" or p.name == "uv.lock":
            continue
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if BAD.search(line):
                hits.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
    assert not hits, "\n".join(hits)
