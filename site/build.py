"""Build the project site into _site/: the landing page, its assets and data, and the docs as HTML.

Usage: python site/build.py [OUTPUT_DIR]      (needs `pip install -e ".[site]"`)

The docs are the markdown files in docs/ and CHANGELOG.md; they stay readable on GitHub, and this
script only renders them. Links between them are rewritten from `.md` to `.html`; other relative
links point at the file on GitHub.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
REPO = "https://github.com/QuantEcon/textstrata"
PAGES = [  # (output name, source, navigation label)
    ("getting-started", ROOT / "docs" / "getting-started.md", "Getting started"),
    ("method", ROOT / "docs" / "method.md", "Method"),
    ("configuration", ROOT / "docs" / "configuration.md", "Configuration"),
    ("artefacts", ROOT / "docs" / "artefacts.md", "Artefacts"),
    ("changelog", ROOT / "CHANGELOG.md", "Changelog"),
]
LINK = re.compile(r"\]\(([^)\s]+)\)")

TEMPLATE = """<!DOCTYPE html>
<html lang="en-AU">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · textstrata</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700;12..96,800&family=Instrument+Sans:wght@400;500;600&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../assets/site.css">
</head>
<body>
<a class="ribbon" href="../#status" aria-label="Status: alpha"><span>Alpha</span></a>
<header class="top">
  <a class="brand" href="../">text<span class="strata-text">strata</span></a>
  <nav aria-label="Site"><a href="../">Home</a><a href="{repo}">GitHub</a></nav>
</header>
<div class="docs">
<aside>
<nav aria-label="Documentation">
{nav}
</nav>
{toc}
</aside>
<article>
{body}
</article>
</div>
</body>
</html>
"""


def rewrite_links(text: str, source: Path) -> str:
    """`.md` links between rendered pages become `.html`; other relative links go to GitHub."""
    names = {src.resolve(): name for name, src, _ in PAGES}

    def fix(m: re.Match) -> str:
        url = m.group(1)
        if url.startswith(("http://", "https://", "#", "mailto:")):
            return m.group(0)
        path, _, frag = url.partition("#")
        target = (source.parent / path).resolve()
        anchor = f"#{frag}" if frag else ""
        if target in names:
            return f"]({names[target]}.html{anchor})"
        if ROOT in target.parents or target == ROOT:
            kind = "tree" if target.is_dir() else "blob"
            return f"]({REPO}/{kind}/main/{target.relative_to(ROOT).as_posix()}{anchor})"
        return m.group(0)

    return LINK.sub(fix, text)


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    (out / "docs").mkdir(parents=True)
    shutil.copy(SITE / "index.html", out / "index.html")
    shutil.copytree(SITE / "assets", out / "assets")
    shutil.copytree(SITE / "data", out / "data")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    for name, src, label in PAGES:
        md = markdown.Markdown(extensions=["tables", "fenced_code", "toc", "sane_lists"],
                               extension_configs={"toc": {"toc_depth": "2-3"}})
        body = md.convert(rewrite_links(src.read_text(encoding="utf-8"), src))
        current = ' aria-current="page"'
        nav = "\n".join(f'<a href="{n}.html"{current if n == name else ""}>{lab}</a>' for n, _, lab in PAGES)
        page = TEMPLATE.format(title=label, repo=REPO, nav=nav, toc=md.toc, body=body)
        (out / "docs" / f"{name}.html").write_text(page, encoding="utf-8")
    print(f"built {out} ({len(PAGES)} docs pages)")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site")
