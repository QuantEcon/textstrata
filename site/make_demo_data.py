"""Build site/data/demo.json, the data behind the project page's live demo.

Usage: python site/make_demo_data.py CONFIG OUT_DIR [--document lectures/money_inflation.md]

CONFIG is the textstrata config a scan was run with and OUT_DIR that scan's artefacts. The page
shows metrics by tier and category only: no author, e-mail or `human_ids` field is read into the
output, and example pairs from documents that list people (`--skip`) are left out.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from textstrata import git
from textstrata.config import load_config
from textstrata.prose import Prose

TIERS = ["ai-initial", "ai-sync", "ai-assisted", "human-editor", "human-translator", "seed"]
PAIRED = {"terminology", "fluency", "retranslation", "punctuation-width", "localise-code-label"}


def timelapse(cfg, out: Path, doc: str) -> list[dict]:
    """One frame per commit since the translation moment: the document's prose lines, top to
    bottom, as run-length-encoded tiers of their last author at that commit."""
    prose = Prose(cfg.prose)
    rows = [json.loads(ln) for ln in (out / "commits.jsonl").open(encoding="utf-8")]
    tier_of = {r["sha"]: r["tier"] for r in rows}
    tier_of.update({r["sha"]: r["tier"] for r in rows if r["document"] == doc})
    mine = sorted((r for r in rows if r["document"] == doc and r["tier"] != "seed"), key=lambda r: r["date"])
    frames = []
    for r in mine:
        try:
            blamed = git.blame_lines(cfg.repo, r["sha"], doc)
        except git.GitError:
            continue
        tiers = [TIERS.index(tier_of.get(sha, "seed")) for sha, _n, text in blamed if prose.is_prose(text)]
        frames.append({"date": r["date"][:10], "tier": r["tier"],
                       "runs": [[t, len(list(g))] for t, g in groupby(tiers)]})
    return frames


def sample_pairs(out: Path, skip: tuple[str, ...], per_tier: int = 2) -> list[dict]:
    rng = random.Random(5)
    by: dict[str, list[dict]] = defaultdict(list)
    for ln in (out / "pairs.jsonl").open(encoding="utf-8"):
        p = json.loads(ln)
        b, a = p["before"].strip(), p["after"].strip()
        if any(s in p["document"] for s in skip) or "github.com" in b + a:
            continue
        if not 10 <= max(len(b), len(a)) <= 64 or (p["category"] in PAIRED and not (b and a)):
            continue
        if p["category"] in ("terminology", "fluency", "retranslation") and (
                p["before"].startswith(" ") or "=" in b or b.startswith("#")):
            continue
        by[p["category"]].append(p)
    picked = []
    for cat in sorted(by):
        pool = sorted(by[cat], key=lambda p: (p["document"], p["sha"], p["before"], p["after"]))
        for tier in ("human-translator", "human-editor", "ai-assisted"):
            same = [p for p in pool if p["tier"] == tier]
            for p in rng.sample(same, min(per_tier, len(same))):
                picked.append({"doc": Path(p["document"]).name, "sha": p["sha"][:7], "date": p["date"],
                               "tier": tier, "cat": cat, "sim": p["similarity"], "ch": p["chars_changed"],
                               "b": p["before"].strip(), "a": p["after"].strip()})
    return picked


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("config")
    ap.add_argument("out_dir")
    ap.add_argument("--document", default="lectures/money_inflation.md")
    ap.add_argument("--skip", nargs="*", default=["about"])
    ap.add_argument("-o", "--output", default=str(Path(__file__).parent / "data" / "demo.json"))
    args = ap.parse_args()
    cfg, out = load_config(args.config), Path(args.out_dir)
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    docs = json.loads((out / "documents.json").read_text(encoding="utf-8"))
    cats: dict[str, Counter] = defaultdict(Counter)
    for ln in (out / "pairs.jsonl").open(encoding="utf-8"):
        p = json.loads(ln)
        cats[p["category"]][p["tier"]] += 1
    overwrote: Counter = Counter()
    for s in run["engine_strata"]:
        overwrote.update(s["overwrote_prose_by_prior_tier"])
    with (out / "substitutions.csv").open(encoding="utf-8", newline="") as fh:
        subs = [{"b": r["before"], "a": r["after"], "n": int(r["count"])} for r in csv.DictReader(fh)]
    frames = timelapse(cfg, out, args.document)
    head = Counter()
    for t, n in frames[-1]["runs"]:
        head[TIERS[t]] += n
    assert dict(head) == docs[args.document]["composition"], "time-lapse disagrees with documents.json"
    data = {
        "corpus": run["config"], "head": run["head"][:7], "tiers": TIERS,
        "documents": run["documents"], "translated": run["translated"], "prose_lines": run["prose_lines"],
        "composition": run["composition"], "pairs": run["pairs"],
        "coverage_pct": run["human_review_coverage_pct"],
        "median_days_to_first_human_touch": run["median_days_to_first_human_touch"],
        "churn": run["prose_churn_by_tier"], "char_churn": run["prose_char_churn_by_tier"],
        "recurring_substitutions": run["recurring_substitutions"],
        "categories": {c: dict(v) for c, v in sorted(cats.items(), key=lambda kv: -sum(kv[1].values()))},
        "overwrote": dict(overwrote),
        "docs": [{"d": Path(k).stem, "p": v["prose_lines_head"], "c": v["composition"],
                  "s": v["baseline_survival_pct"], "state": v["review_state"]}
                 for k, v in sorted(docs.items()) if v["translated"]],
        "substitutions": subs[:40],
        "timelapse": {"document": Path(args.document).name, "frames": frames},
        "examples": sample_pairs(out, tuple(args.skip)),
    }
    Path(args.output).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
    print(f"wrote {args.output}: {len(frames)} frames, {len(data['examples'])} example pairs")


if __name__ == "__main__":
    main()
