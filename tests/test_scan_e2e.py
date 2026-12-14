"""The main scan path end to end against a synthetic repository — no external checkout.

Four documents seeded in English and machine-translated in one commit, then:

    a.md  only a code-only roster commit (not a touch)  -> machine-only
    b.md  one roster edit                              -> human-touched
    c.md  one roster edit, then two machine syncs, the
          first overwriting the editor's line          -> audit-stale (stale_after_syncs: 2)
    d.md  a sync, a roster edit, then one sync: just
          below the threshold, earlier sync not counted -> human-touched

A synthetic source repository and state files give c.md two pending source
commits and a.md none. The scan runs through the `scan` command and is read back
through `summary`.
"""
import json
import os
import subprocess

import pytest

from textstrata.cli import main

ED = ("Ed", "ed@example.org")
ENGINE = ("Engine", "engine@example.org")
SEED = ("Seeder", "seed@example.org")


def git(repo, *args, date=None, who=ENGINE):
    env = dict(os.environ,
               GIT_AUTHOR_NAME=who[0], GIT_AUTHOR_EMAIL=who[1],
               GIT_COMMITTER_NAME=who[0], GIT_COMMITTER_EMAIL=who[1],
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, msg, date, who=ENGINE):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg, date=date, who=who)
    return git(repo, "rev-parse", "HEAD")


def write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture(scope="module")
def scanned(tmp_path_factory):
    root = tmp_path_factory.mktemp("e2e")
    # source repository: c.md moves on twice after the recorded source-sha
    src = root / "source"
    src.mkdir()
    git(src, "init", "-q")
    for name in ("a", "b", "c"):
        write(src, f"lectures/{name}.md", f"# Lecture {name}\n\nEnglish text.\n")
    src_base = commit(src, "Source lectures", "2025-01-01T00:00:00+00:00")
    write(src, "lectures/c.md", "# Lecture c\n\nEnglish text, revised.\n")
    commit(src, "Revise c", "2025-02-01T00:00:00+00:00")
    write(src, "lectures/c.md", "# Lecture c\n\nEnglish text, revised again.\n")
    commit(src, "Revise c again", "2025-03-01T00:00:00+00:00")
    write(src, "README.md", "unrelated\n")
    src_head = commit(src, "Unrelated source change", "2025-03-02T00:00:00+00:00")

    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    shas = {}
    for name in ("a", "b", "c", "d"):
        write(repo, f"lectures/{name}.md", f"# Lecture {name}\n\nAn English seed paragraph.\n\nAnother one.\n")
    shas["seed"] = commit(repo, "Seed", "2025-01-10T00:00:00+00:00", who=SEED)
    for name, label in (("a", "甲"), ("b", "乙"), ("c", "丙"), ("d", "丁")):
        write(repo, f"lectures/{name}.md", f"# 讲座{label}\n\n第一段机器译文。\n\n第二段机器译文。\n")
    write(repo, ".translate/state/a.md.yml", f"source-sha: {src_head}\nmodel: m-1\ntool-version: 1.0\n")
    write(repo, ".translate/state/c.md.yml", f"source-sha: {src_base}\nmodel: m-1\ntool-version: 1.0\n")
    shas["translation"] = commit(repo, "Machine translation", "2025-01-20T00:00:00+00:00")
    write(repo, "lectures/d.md", "# 讲座丁\n\n第一段机器译文。\n\n第二段机器同步。\n")
    shas["sync_d1"] = commit(repo, "[translation-sync] d", "2025-01-25T00:00:00+00:00")
    write(repo, "lectures/b.md", "# 讲座乙\n\n第一段人工修订的译文。\n\n第二段机器译文。\n")
    write(repo, "lectures/c.md", "# 讲座丙\n\n第一段人工修订的译文。\n\n第二段机器译文。\n")
    write(repo, "lectures/d.md", "# 讲座丁\n\n第一段人工修订的译文。\n\n第二段机器同步。\n")
    shas["edit"] = commit(repo, "Review b, c and d", "2025-02-01T00:00:00+00:00", who=ED)
    # a roster commit that changes only code: a technical fix, not a human touch
    write(repo, "lectures/a.md", "# 讲座甲\n\n第一段机器译文。\n\n第二段机器译文。\n\nx = 1\n")
    shas["code_fix"] = commit(repo, "Add a code cell to a", "2025-02-10T00:00:00+00:00", who=ED)
    write(repo, "lectures/c.md", "# 讲座丙\n\n第一段机器重新同步。\n\n第二段机器译文。\n")
    shas["sync1"] = commit(repo, "[translation-sync] c", "2025-03-01T00:00:00+00:00")
    write(repo, "lectures/c.md", "# 讲座丙\n\n第一段机器重新同步。\n\n第二段机器再次同步。\n")
    shas["sync2"] = commit(repo, "[translation-sync] c again", "2025-04-01T00:00:00+00:00")
    write(repo, "lectures/d.md", "# 讲座丁\n\n第一段人工修订的译文。\n\n第二段机器再次同步。\n")
    shas["sync_d2"] = commit(repo, "[translation-sync] d again", "2025-04-15T00:00:00+00:00")

    write(root, "roster.yml", "people:\n  - id: ed\n    role: editor\n    emails: [ed@example.org]\n")
    write(root, "cfg.yml",
          "name: synthetic\n"
          "repo: repo\n"
          "files: 'lectures/*.md'\n"
          "source: {repo: source}\n"
          "baseline: {strategy: script-jump}\n"
          "machine: {sync: ['\\[translation-sync\\]'], state_dir: .translate/state}\n"
          "people: {roster: roster.yml}\n"
          "review_state: {stale_after_syncs: 2}\n")
    out = root / "out"
    return root, out, shas


@pytest.fixture(scope="module")
def artefacts(scanned):
    root, out, shas = scanned
    # through the CLI, as a user runs it
    rc = main(["scan", str(root / "cfg.yml"), "-o", str(out), "-q"])
    assert rc == 0
    docs = json.loads((out / "documents.json").read_text(encoding="utf-8"))
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    overwrites = json.loads((out / "overwrites.json").read_text(encoding="utf-8"))
    return run, docs, overwrites, shas


def test_scan_command_prints_corpus_summary(scanned, capsys):
    root, _out, _shas = scanned
    rc = main(["scan", str(root / "cfg.yml"), "-o", str(root / "out-cli"), "-q"])
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["config"] == "synthetic"
    assert printed["translated"] == 4
    assert printed["prose_lines"] == 12
    assert printed["review_state"] == {"machine-only": 1, "human-touched": 2, "audit-stale": 1}


def test_translation_moment_and_composition(artefacts):
    run, docs, _ow, shas = artefacts
    for d in docs.values():
        assert d["translated"] and d["translation_sha"] == shas["translation"]
    assert docs["lectures/a.md"]["composition"] == {"ai-initial": 3}
    assert docs["lectures/b.md"]["composition"] == {"ai-initial": 2, "human-editor": 1}
    assert docs["lectures/c.md"]["composition"] == {"ai-initial": 1, "ai-sync": 2}
    assert docs["lectures/d.md"]["composition"] == {"ai-initial": 1, "human-editor": 1, "ai-sync": 1}
    # baseline survival is the ai-initial share of prose lines at HEAD
    assert {f: d["baseline_survival_pct"] for f, d in docs.items()} == {
        "lectures/a.md": 100.0, "lectures/b.md": 66.7, "lectures/c.md": 33.3, "lectures/d.md": 33.3}
    assert run["documents"] == 4 and run["translated"] == 4
    assert run["prose_lines"] == 12
    assert run["composition"] == {"ai-initial": 7, "human-editor": 2, "ai-sync": 3}
    assert run["composition_pct"] == {"ai-initial": 58.3, "human-editor": 16.7, "ai-sync": 25.0}


def test_review_states(artefacts):
    run, docs, _ow, _shas = artefacts
    a, b, c, d = (docs[f"lectures/{n}.md"] for n in "abcd")
    # a roster commit that changed no prose line is a technical fix, not a touch
    assert a["review_state"] == "machine-only"
    assert a["commits_by_tier"] == {"human-editor": 1}
    assert a["first_human_touch"] is None and a["prose_churn_by_tier"] == {"human-editor": 0}
    assert b["review_state"] == "human-touched"
    assert b["syncs_since_last_human_touch"] == 0
    assert b["days_to_first_human_touch"] == 12
    assert b["human_ids"] == ["ed"]
    assert b["prose_churn_by_tier"] == {"human-editor": 2}
    assert c["review_state"] == "audit-stale"
    assert c["syncs_since_last_human_touch"] == 2
    assert c["commits_by_tier"] == {"human-editor": 1, "ai-sync": 2}
    assert c["prose_churn_by_tier"] == {"human-editor": 2, "ai-sync": 4}
    # one sync after the touch, just below stale_after_syncs: 2; the sync before the
    # touch is not counted
    assert d["commits_by_tier"] == {"ai-sync": 2, "human-editor": 1}
    assert d["syncs_since_last_human_touch"] == 1
    assert d["review_state"] == "human-touched"
    assert run["review_state"] == {"machine-only": 1, "human-touched": 2, "audit-stale": 1}


def test_overwrites_by_prior_tier(artefacts):
    _run, _docs, ow, shas = artefacts
    assert sorted(ow) == sorted([shas["sync1"], shas["sync2"], shas["sync_d1"], shas["sync_d2"]])
    first = ow[shas["sync1"]]["documents"]["lectures/c.md"]
    # the first sync replaced the editor's line
    assert first["prose_deleted_by_prior_tier"] == {"human-editor": 1}
    assert first["examples"] == [{"line": 3, "before": "第一段人工修订的译文。", "after": "第一段机器重新同步。"}]
    # the second replaced a line of the machine's first draft (no human example recorded)
    second = ow[shas["sync2"]]["documents"]["lectures/c.md"]
    assert second["prose_deleted_by_prior_tier"] == {"ai-initial": 1}
    assert second["examples"] == []
    # d.md's later sync replaced a line its earlier sync wrote
    assert ow[shas["sync_d2"]]["documents"]["lectures/d.md"]["prose_deleted_by_prior_tier"] == {"ai-sync": 1}


def test_pairs_from_roster_edit(scanned, artefacts):
    _root, out, _shas = scanned
    shas = artefacts[3]
    pairs = [json.loads(ln) for ln in (out / "pairs.jsonl").open(encoding="utf-8")]
    # sync and seed commits yield no pairs; the editor's prose commit yields one per
    # document, and the code-only commit one code-or-markup addition
    assert sorted((p["document"], p["sha"], p["tier"], p["category"]) for p in pairs) == [
        ("lectures/a.md", shas["code_fix"][:8], "human-editor", "code-or-markup"),
        ("lectures/b.md", shas["edit"][:8], "human-editor", "terminology"),
        ("lectures/c.md", shas["edit"][:8], "human-editor", "terminology"),
        ("lectures/d.md", shas["edit"][:8], "human-editor", "terminology")]


def test_freshness_against_source(artefacts):
    _run, docs, _ow, _shas = artefacts
    a, b, c = (docs[f"lectures/{n}.md"]["source"] for n in "abc")
    assert a["pending_commits"] == 0
    assert c["pending_commits"] == 2
    assert c["pending_subjects"] == ["Revise c again", "Revise c"]
    assert c["model"] == "m-1"
    # no state file: freshness unknown, not zero
    assert b["source_sha"] is None and b["pending_commits"] is None


def test_summary_command(scanned, artefacts, capsys):
    _root, out, _shas = scanned
    capsys.readouterr()
    assert main(["summary", str(out)]) == 0
    text = capsys.readouterr().out
    assert "synthetic @ " in text
    assert "4/4 documents translated, 12 prose lines" in text
    assert "ai-initial" in text and "58.3%" in text
    assert "'audit-stale': 1" in text
    assert "pairs: 4" in text
