"""The project site: link rewriting in the docs build, and the published demo data's privacy contract."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "site" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_demo_data_is_by_tier_and_category_only():
    text = (ROOT / "site" / "data" / "demo.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert "@" not in text                      # no e-mail address anywhere
    assert not re.search(r'"(author|email|human_ids|roster_id|author_login)"', text)
    assert set(data["composition"]) <= set(data["tiers"])
    last = data["timelapse"]["frames"][-1]["runs"]
    assert all(0 <= t < len(data["tiers"]) and n > 0 for t, n in last)


def test_docs_links_are_rewritten(tmp_path):
    pytest.importorskip("markdown")
    build = _load("build")
    src = ROOT / "docs" / "getting-started.md"
    out = build.rewrite_links("[a](method.md#known-limits) [b](../configs/quantecon/) "
                              "[c](https://example.org/x.md) [d](#step-4-scan)", src)
    assert "](method.html#known-limits)" in out
    assert "](https://github.com/QuantEcon/textstrata/tree/main/configs/quantecon)" in out
    assert "](https://example.org/x.md)" in out and "](#step-4-scan)" in out
    build.build(tmp_path / "site")
    for page in ("index.html", "docs/getting-started.html", "docs/artefacts.html", "data/demo.json"):
        assert (tmp_path / "site" / page).is_file()
    html = (tmp_path / "site" / "docs" / "method.html").read_text(encoding="utf-8")
    assert not re.search(r'href="[^"#:]+\.md[#"]', html)    # no link left pointing at markdown
