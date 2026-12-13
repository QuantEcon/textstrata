"""Commits are ordered by history position, not by comparing author-date strings.

A roster edit authored in UTC one real hour after a `+08:00` translation reads as
earlier when the ISO strings are compared as text ("03:00+00:00" < "10:00+08:00");
it must still count as after the translation moment.
"""
import json
import os
import subprocess

import pytest

from textstrata.config import Config, load_overrides
from textstrata.roster import Roster
from textstrata.scan import scan
from textstrata.tiers import TierContext

ROSTER = "people:\n  - id: ed\n    role: editor\n    emails: [ed@example.org]\n"


def git(repo, *args, date=None, who=("Engine", "engine@example.org")):
    env = dict(os.environ,
               GIT_AUTHOR_NAME=who[0], GIT_AUTHOR_EMAIL=who[1],
               GIT_COMMITTER_NAME=who[0], GIT_COMMITTER_EMAIL=who[1],
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, msg, date, who=("Engine", "engine@example.org")):
    git(repo, "add", "-A")
    git(repo, "commit", "-m", msg, date=date, who=who)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def tz_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lectures").mkdir(parents=True)
    git(repo, "init", "-q")
    doc = repo / "lectures" / "a.md"
    shas = {}
    doc.write_text("# Lecture\n\nAn English seed paragraph.\n", encoding="utf-8")
    shas["seed"] = commit(repo, "Seed", "2025-03-01T09:00:00+00:00")
    doc.write_text("# 讲座\n\n这些代理人都居住在一个单位正方形上。\n", encoding="utf-8")
    # 02:00 UTC
    shas["translation"] = commit(repo, "Machine translation", "2025-03-17T10:00:00+08:00")
    doc.write_text("# 讲座\n\n这些个体都居住在一个单位正方形上。\n", encoding="utf-8")
    # 03:00 UTC: one real hour after the translation, but earlier as a string
    shas["edit"] = commit(repo, "Fix terminology", "2025-03-17T03:00:00+00:00",
                          who=("Ed", "ed@example.org"))
    (tmp_path / "roster.yml").write_text(ROSTER, encoding="utf-8")
    return repo, shas


def make_cfg(repo, tmp_path):
    cfg = Config(name="t", repo=repo, base_dir=tmp_path)
    cfg.people.roster = str(tmp_path / "roster.yml")
    return cfg


def test_utc_edit_after_plus8_translation_counts(tz_repo, tmp_path):
    repo, shas = tz_repo
    with open(os.devnull, "w") as devnull:
        run = scan(make_cfg(repo, tmp_path), tmp_path / "out", log=devnull)
    d = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/a.md"]
    assert d["translation_sha"] == shas["translation"]
    # blame credits the editor, and so do the flow metrics
    assert d["composition"].get("human-editor", 0) == 1
    assert d["review_state"] == "human-touched"
    assert d["first_human_touch"] == d["last_human_touch"]
    assert d["commits_by_tier"] == {"human-editor": 1}
    assert d["prose_churn_by_tier"]["human-editor"] == 2
    assert d["days_to_first_human_touch"] == 0
    pairs = [json.loads(ln) for ln in (tmp_path / "out" / "pairs.jsonl").open(encoding="utf-8")]
    assert [(p["sha"], p["tier"], p["category"]) for p in pairs] == [
        (shas["edit"][:8], "human-editor", "terminology")]
    assert run["review_state"] == {"human-touched": 1}


def test_syncs_since_touch_by_history_position(tz_repo, tmp_path):
    repo, _shas = tz_repo
    doc = repo / "lectures" / "a.md"
    # a second edit at 03:30 UTC written at -04:00, then a sync at 04:00 UTC written
    # at -07:00: both read as earlier than the first edit when compared as text
    doc.write_text("# 讲座\n\n这些个体都居住在一个正方形上。\n", encoding="utf-8")
    commit(repo, "Second fix", "2025-03-16T23:30:00-04:00", who=("Ed", "ed@example.org"))
    doc.write_text("# 讲座\n\n这些个体都居住在一个正方形上。\n\n机器同步的新段落。\n", encoding="utf-8")
    commit(repo, "[translation-sync] resync", "2025-03-16T21:00:00-07:00")
    cfg = make_cfg(repo, tmp_path)
    cfg.machine.sync = [r"\[translation-sync\]"]
    cfg.review_state.stale_after_syncs = 1
    with open(os.devnull, "w") as devnull:
        scan(cfg, tmp_path / "out", log=devnull)
    d = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/a.md"]
    # first and last touch by instant, whatever the strings say
    assert d["last_human_touch"] == "2025-03-16T23:30:00-04:00"
    assert d["first_human_touch"] == "2025-03-17T03:00:00+00:00"
    # the sync came after it in history, so it counts
    assert d["syncs_since_last_human_touch"] == 1
    assert d["review_state"] == "audit-stale"


def test_classify_sha_uses_parsed_dates(tz_repo, tmp_path):
    repo, shas = tz_repo
    # an off-roster commit at 04:00 UTC, two hours after the 02:00 UTC translation
    (repo / "notes.md").write_text("notes\n", encoding="utf-8")
    sha = commit(repo, "Notes", "2025-03-17T04:00:00+00:00", who=("Someone", "x@example.org"))
    cfg = make_cfg(repo, tmp_path)
    ctx = TierContext(cfg, Roster.load(cfg.resolve(cfg.people.roster)), load_overrides(cfg))
    # after the translation, so default-deny, not seed
    assert ctx.classify_sha(repo, sha, shas["translation"], "2025-03-17T10:00:00+08:00") == "ai-assisted"
    assert ctx.classify_sha(repo, sha, shas["translation"], "2025-03-17T13:00:00+08:00") == "seed"
