"""run.json records its inputs and the corpus roll-ups (synthetic repository)."""
import hashlib
import io
import json
import os
import subprocess

import pytest

from textstrata.config import load_config
from textstrata.scan import scan

ED = ("Ed", "ed@example.org")
ENGINE = ("Engine", "engine@example.org")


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


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    src = tmp_path / "source"
    src.mkdir()
    git(src, "init", "-q")
    write(src, "lectures/a.md", "# A\n\nEnglish.\n")
    src_head = commit(src, "Source", "2025-01-01T00:00:00+00:00")

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    for n in "abc":
        write(repo, f"lectures/{n}.md", "# Lecture\n\nEnglish seed.\n")
    commit(repo, "Seed", "2025-01-10T00:00:00+00:00")
    for n in "abc":
        write(repo, f"lectures/{n}.md", "# 讲座\n\n第一段机器译文。\n\n第二段机器译文。\n\nx = 1\n")
    commit(repo, "Machine translation", "2025-01-20T00:00:00+00:00")
    # a.md: edited 10 days after translation; b.md: 30 days; c.md: never
    write(repo, "lectures/a.md", "# 讲座\n\n第一段人工修订。\n\n第二段机器译文。\n\nx = 1\n")
    commit(repo, "Edit a", "2025-01-30T00:00:00+00:00", who=ED)
    write(repo, "lectures/b.md", "# 讲座\n\n第一段机器译文。\n\n第二段人工修订的译文。\n\nx = 1\n")
    commit(repo, "Edit b", "2025-02-19T00:00:00+00:00", who=ED)
    # a sync adds two prose lines to c.md and rewrites one
    write(repo, "lectures/c.md", "# 讲座\n\n第一段机器同步。\n\n第二段机器译文。\n\n新的一段。\n\n又一段。\n\nx = 1\n")
    commit(repo, "[translation-sync] c", "2025-03-01T00:00:00+00:00")

    write(tmp_path, "roster.yml", "people:\n  - id: ed\n    role: editor\n    emails: [ed@example.org]\n")
    write(tmp_path, "overrides.yml", "overrides: {}\n")
    write(tmp_path, "cfg.yml",
          "name: t\nrepo: repo\nsource: {repo: source}\n"
          "machine: {sync: ['\\[translation-sync\\]']}\n"
          "people: {roster: roster.yml}\noverrides: overrides.yml\n")
    return tmp_path, src_head


def sha256(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run_scan(root, out):
    with open(os.devnull, "w") as devnull:
        return scan(load_config(root / "cfg.yml"), out, log=devnull)


def test_inputs_recorded(project):
    root, src_head = project
    run = run_scan(root, root / "out")
    assert run["source_head"] == src_head
    inputs = run["inputs"]
    assert inputs["config_sha256"] == sha256(root / "cfg.yml")
    assert inputs["roster_sha256"] == sha256(root / "roster.yml")
    assert inputs["overrides_sha256"] == sha256(root / "overrides.yml")
    assert inputs["git_version"].startswith("git version ")
    # written to disk as returned
    assert json.loads((root / "out" / "run.json").read_text(encoding="utf-8"))["inputs"] == inputs


def test_corpus_rollups(project):
    root, _ = project
    run = run_scan(root, root / "out")
    assert run["prose_churn_by_tier"] == {"ai-sync": 4, "human-editor": 4}
    docs = json.loads((root / "out" / "documents.json").read_text(encoding="utf-8"))
    for key in ("prose_churn_by_tier", "prose_char_churn_by_tier"):
        total: dict = {}
        for d in docs.values():
            for tier, n in d[key].items():
                total[tier] = total.get(tier, 0) + n
        assert run[key] == total
    # three initial translations of three prose lines each, plus the sync's three added lines
    assert run["machine_delivered_prose_lines"] == 3 * 3 + 3
    assert run["human_touched_documents"] == 2
    assert run["human_review_coverage_pct"] == 66.7
    assert run["median_days_to_first_human_touch"] == 20.0   # median of 10 and 30
    assert isinstance(run["median_days_to_first_human_touch"], float)


def test_rollups_deterministic_and_no_person_fields(project):
    root, _ = project
    a = run_scan(root, root / "out1")
    b = run_scan(root, root / "out2")
    a.pop("scanned_at")
    b.pop("scanned_at")
    assert a == b
    assert "human_ids" not in json.dumps(a)


def test_without_optional_inputs(project):
    root, _ = project
    write(root, "cfg.yml", "name: t\nrepo: repo\nmachine: {sync: ['\\[translation-sync\\]']}\n")
    run = run_scan(root, root / "out")
    assert run["source_head"] is None
    assert run["inputs"]["roster_sha256"] is None and run["inputs"]["overrides_sha256"] is None
    assert run["inputs"]["config_sha256"] == sha256(root / "cfg.yml")
    assert run["human_touched_documents"] == 0
    assert run["human_review_coverage_pct"] == 0.0
    assert run["median_days_to_first_human_touch"] is None


def test_median_is_float_for_odd_counts(project):
    root, _ = project
    # an override takes b.md's edit out of the roster tiers: one touched document
    edit_b = git(root / "repo", "log", "--format=%H", "--grep", "Edit b")
    write(root, "overrides.yml", f"overrides: {{{edit_b}: ai-assisted}}\n")
    run = run_scan(root, root / "out")
    assert run["human_touched_documents"] == 1
    assert run["median_days_to_first_human_touch"] == 10.0
    assert isinstance(run["median_days_to_first_human_touch"], float)


@pytest.mark.parametrize("source", ["does-not-exist", "notgit"])
def test_missing_or_broken_source_checkout(project, source):
    root, _ = project
    (root / "notgit").mkdir()
    # a state file with a source-sha, so the freshness pass would query the source too
    write(root, "repo/.translate/state/a.md.yml", "source-sha: 0123456789abcdef\n")
    commit(root / "repo", "State file", "2025-03-02T00:00:00+00:00")
    write(root, "cfg.yml", f"name: t\nrepo: repo\nsource: {{repo: {source}}}\n"
                           "machine: {sync: ['\\[translation-sync\\]'], state_dir: .translate/state}\n")
    log = io.StringIO()
    run = scan(load_config(root / "cfg.yml"), root / "out", log=log)
    assert run["source_head"] is None
    assert f"source repo {root / source}" in log.getvalue()
    assert "source_head is null" in log.getvalue()
    docs = json.loads((root / "out" / "documents.json").read_text(encoding="utf-8"))
    assert docs["lectures/a.md"]["source"]["pending_commits"] is None
