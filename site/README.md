# The project site

The site published at <https://quantecon.github.io/textstrata/> is built from this folder and from `docs/`.

| Path | What it is |
|---|---|
| `index.html`, `assets/` | the project page, its stylesheet and script; no build step of their own |
| `data/demo.json` | the data behind the page's demo, generated from a real scan |
| `build.py` | copies the page into `_site/` and renders `docs/*.md` and `CHANGELOG.md` as HTML |
| `make_demo_data.py` | regenerates `data/demo.json` from a scan's artefacts |

## Building and previewing

```sh
pip install -e ".[site]"
python site/build.py
python -m http.server -d _site 8000
```

The `Pages` workflow runs the same build on every push to `main` and deploys it. Pages must be enabled once in the repository settings, with **GitHub Actions** as the source.

## Regenerating the demo data

The demo shows QuantEcon's `lecture-intro.zh-cn` at commit `0466562`, the checkout the regression test pins. It needs the project roster, so that the human tiers are populated:

```sh
textstrata scan configs/quantecon/intro-zh-cn.yml -o out/intro-zh-cn
python site/make_demo_data.py configs/quantecon/intro-zh-cn.yml out/intro-zh-cn
```

`demo.json` holds metrics by tier and category, the tier of each prose line of one lecture at each commit, and example edit pairs from the public repository. It holds no author, e-mail or roster id, and example pairs from the contributors page are left out. Check the diff before committing a regenerated file.
