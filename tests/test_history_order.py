"""Commits are ordered by history position, not by comparing author-date strings.

A roster edit authored in UTC one real hour after a `+08:00` translation reads as
earlier when the ISO strings are compared as text ("03:00+00:00" < "10:00+08:00");
it must still count as after the translation moment.
"""
import json
import os
import subprocess
from datetime import datetime

import pytest

from textstrata.config import Config, load_overrides
from textstrata.roster import Roster
from textstrata.scan import scan
from textstrata.tiers import TierContext

ROSTER = "people:\n  - id: ed\n    role: editor\n    emails: [ed@example.org]\n"


def git(repo, *args, date=None, who=("Engine", "engine@example.org"), cdate=None):
    env = dict(os.environ,
               GIT_AUTHOR_NAME=who[0], GIT_AUTHOR_EMAIL=who[1],
               GIT_COMMITTER_NAME=who[0], GIT_COMMITTER_EMAIL=who[1],
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    if cdate:
        env["GIT_COMMITTER_DATE"] = cdate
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
    # first and last touch by history position, whatever the strings say
    # git renders a UTC offset as either Z or +00:00 depending on version: compare instants
    assert datetime.fromisoformat(d["last_human_touch"]) == datetime.fromisoformat("2025-03-16T23:30:00-04:00")
    assert datetime.fromisoformat(d["first_human_touch"]) == datetime.fromisoformat("2025-03-17T03:00:00+00:00")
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


def scan_doc(repo, tmp_path):
    with open(os.devnull, "w") as devnull:
        scan(make_cfg(repo, tmp_path), tmp_path / "out", log=devnull)
    return json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/a.md"]


def init_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lectures").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (tmp_path / "roster.yml").write_text(ROSTER, encoding="utf-8")
    return repo, repo / "lectures" / "a.md"


def test_skewed_author_date_floors_days_to_first_touch(tmp_path):
    # a roster edit after the translation in history whose author date is two days
    # earlier (rebased, or a wrong clock): counted, with the day count floored at 0
    repo, doc = init_repo(tmp_path)
    doc.write_text("# L\n\nEnglish seed.\n", encoding="utf-8")
    commit(repo, "seed", "2025-03-01T00:00:00+00:00")
    doc.write_text("# 讲座\n\n这些代理人都居住在一个单位正方形上。\n", encoding="utf-8")
    commit(repo, "mt", "2025-03-17T00:00:00+00:00")
    doc.write_text("# 讲座\n\n这些个体都居住在一个单位正方形上。\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fix", date="2025-03-15T00:00:00+00:00",
        cdate="2025-03-18T00:00:00+00:00", who=("Ed", "ed@example.org"))
    d = scan_doc(repo, tmp_path)
    assert d["review_state"] == "human-touched"
    assert d["commits_by_tier"] == {"human-editor": 1}
    assert d["days_to_first_human_touch"] == 0


def test_history_is_ancestry_order_under_committer_skew(tmp_path):
    # an editor branches off the translation with a committer clock a day early; main
    # moves on and merges the branch. git's default walk lists the edit before its
    # parent; in ancestry order the translation stays the moment
    repo, doc = init_repo(tmp_path)
    doc.write_text("# L\n\nEnglish seed.\n\nSecond para.\n", encoding="utf-8")
    commit(repo, "seed", "2025-03-01T00:00:00+00:00")
    doc.write_text("# 讲座\n\n这些代理人都居住在一个单位正方形上。\n\n第二段。\n", encoding="utf-8")
    mt = commit(repo, "mt", "2025-03-17T00:00:00+00:00")
    git(repo, "checkout", "-q", "-b", "ed")
    doc.write_text("# 讲座\n\n这些个体都居住在一个单位正方形上。\n\n第二段。\n", encoding="utf-8")
    commit(repo, "fix", "2025-03-16T00:00:00+00:00", who=("Ed", "ed@example.org"))
    git(repo, "checkout", "-q", "main")
    (repo / "other.txt").write_text("x\n", encoding="utf-8")
    commit(repo, "other", "2025-03-18T00:00:00+00:00")
    git(repo, "merge", "-q", "--no-ff", "ed", "-m", "merge", date="2025-03-19T00:00:00+00:00")
    d = scan_doc(repo, tmp_path)
    assert d["translation_sha"] == mt
    assert d["composition"] == {"ai-initial": 2, "human-editor": 1}
    assert d["review_state"] == "human-touched"
