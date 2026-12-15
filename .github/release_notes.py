"""Print one version's section of CHANGELOG.md: `python .github/release_notes.py 0.1.0`."""
import re
import sys
from pathlib import Path

version = sys.argv[1]
text = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
m = re.search(rf"^## {re.escape(version)}\b.*?\n(.*?)(?=^## |\Z)", text, flags=re.MULTILINE | re.DOTALL)
if not m:
    sys.exit(f"no section for {version} in CHANGELOG.md")
print(m.group(1).strip())
