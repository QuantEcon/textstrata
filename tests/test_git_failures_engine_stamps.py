"""Failed git calls reach the scan log; overwrites carry a per-document engine stamp."""
import io
import json
import os
import subprocess

import pytest

import textstrata.git as git_mod
import textstrata.scan as scan_mod
from textstrata.config import Config
from textstrata.git import GitError
from textstrata.scan import scan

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


def commit(repo, msg, date):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg, date=date)
    return git(repo, "rev-parse", "HEAD")


def write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    shas = {}
    write(repo, "lectures/a.md", "# A\n\nEnglish seed.\n")
    write(repo, "lectures/b.md", "# B\n\nEnglish seed.\n")
    commit(repo, "Seed", "2025-01-01T00:00:00+00:00")
    # both documents translated, each with its own state record
    write(repo, "lectures/a.md", "# 讲座甲\n\n甲的第一段。\n")
    write(repo, "lectures/b.md", "# 讲座乙\n\n乙的第一段。\n")
    write(repo, ".translate/state/a.md.yml", "model: alpha\ntool-version: 1.0\n")
    write(repo, ".translate/state/b.md.yml", "model: beta\ntool-version: 2.0\n")
    shas["translation"] = commit(repo, "Machine translation", "2025-01-10T00:00:00+00:00")
    # one sync touches both documents; their state files record different engines
    write(repo, "lectures/a.md", "# 讲座甲\n\n甲的同步段落。\n")
    write(repo, "lectures/b.md", "# 讲座乙\n\n乙的同步段落。\n")
    write(repo, ".translate/state/a.md.yml", "model: alpha\ntool-version: 1.1\n")
    write(repo, ".translate/state/b.md.yml", "model: beta\ntool-version: 2.1\n")
    shas["sync"] = commit(repo, "[translation-sync] a and b", "2025-02-01T00:00:00+00:00")
    return repo, shas


def make_cfg(repo):
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.machine.sync = [r"\[translation-sync\]"]
    cfg.machine.state_dir = ".translate/state"
    return cfg


def test_per_document_engine_stamp(repo, tmp_path):
    repo, shas = repo
    run = scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    ow = json.loads((tmp_path / "out" / "overwrites.json").read_text(encoding="utf-8"))
    rec = ow[shas["sync"]]
    a, b = rec["documents"]["lectures/a.md"], rec["documents"]["lectures/b.md"]
    assert (a["engine_model"], a["engine_tool_version"]) == ("alpha", "1.1")
    assert (b["engine_model"], b["engine_tool_version"]) == ("beta", "2.1")
    # the top-level stamp stays: the first document's record
    assert (rec["engine_model"], rec["engine_tool_version"]) == ("alpha", "1.1")
    # each document's overwritten prose is credited to its own engine
    strata = {(s["model"], s["tool_version"]): s for s in run["engine_strata"]}
    assert strata[("alpha", "1.1")]["overwrote_prose_by_prior_tier"] == {"ai-initial": 1}
    assert strata[("beta", "2.1")]["overwrote_prose_by_prior_tier"] == {"ai-initial": 1}


def test_strata_sync_counts(repo, tmp_path):
    repo, shas = repo
    # a second sync touches a.md only; its record is the one last in force (alpha 1.1)
    write(repo, "lectures/a.md", "# 讲座甲\n\n甲的第二次同步。\n")
    sync2 = commit(repo, "[translation-sync] a again", "2025-03-01T00:00:00+00:00")
    # a third sync touches both documents, and both state files record the same engine
    write(repo, "lectures/a.md", "# 讲座甲\n\n甲的第三次同步。\n")
    write(repo, "lectures/b.md", "# 讲座乙\n\n乙的第二次同步。\n")
    write(repo, ".translate/state/a.md.yml", "model: gamma\ntool-version: 3.0\n")
    write(repo, ".translate/state/b.md.yml", "model: gamma\ntool-version: 3.0\n")
    sync3 = commit(repo, "[translation-sync] a and b again", "2025-04-01T00:00:00+00:00")
    run = scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    strata = {(s["model"], s["tool_version"]): s for s in run["engine_strata"]}
    # strata with sync work (a stratum may exist for other machine work only)
    assert {k: (s["sync_commits"], s["sync_document_rows"]) for k, s in strata.items()
            if s["sync_commits"]} == {
        ("alpha", "1.1"): (2, 2), ("beta", "2.1"): (1, 1), ("gamma", "3.0"): (1, 2)}
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").read_text(encoding="utf-8").splitlines()]
    syncs = [r for r in rows if r["tier"] == "ai-sync"]
    assert {r["sha"] for r in syncs} == {shas["sync"], sync2, sync3}
    # sync_commits counts the two-engine sync in both strata: 4 for 3 sync commits
    assert sum(s["sync_commits"] for s in strata.values()) == 4
    # a stratum without sync commits has no sync rows either
    assert all(s["sync_document_rows"] == 0 for s in strata.values() if not s["sync_commits"])
    # sync_document_rows is additive: it totals the ai-sync rows
    assert sum(s["sync_document_rows"] for s in strata.values()) == len(syncs) == 5


def test_failed_git_show_is_logged(repo, tmp_path, monkeypatch):
    repo, shas = repo
    real = git_mod._show_cached

    def flaky(r, sha, path):
        if sha == shas["translation"] and path == "lectures/b.md":
            return "", f"git show {sha}:{path}: fatal: simulated\n"
        return real(r, sha, path)

    flaky.cache_clear = real.cache_clear  # a scan that clears git caches calls this
    monkeypatch.setattr(git_mod, "_show_cached", flaky)
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    lines = [ln.strip() for ln in log.getvalue().splitlines() if "git show" in ln]
    sha = shas["translation"]
    # the translation-moment search hit it, so b.md's moment moved on: the log says why
    assert lines == [f"lectures/b.md @ {sha[:7]}: git show {sha}:lectures/b.md: fatal: simulated"]


def test_failed_git_diff_is_logged(repo, tmp_path, monkeypatch):
    repo, shas = repo
    real = scan_mod.diff_u0

    def flaky(r, sha, path, old_path=None):
        if sha == shas["sync"] and path == "lectures/b.md":
            raise GitError(f"git diff -U0 {sha}^ {sha} -- {path}: fatal: simulated")
        return real(r, sha, path, old_path)

    monkeypatch.setattr(scan_mod, "diff_u0", flaky)
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    lines = [ln.strip() for ln in log.getvalue().splitlines() if "git diff" in ln]
    sha = shas["sync"]
    assert lines == [f"lectures/b.md @ {sha[:7]}: git diff -U0 {sha}^ {sha} -- lectures/b.md: fatal: simulated"]
    # the gap is real: b.md's sync contributes no overwrite evidence
    ow = json.loads((tmp_path / "out" / "overwrites.json").read_text(encoding="utf-8"))
    assert list(ow[shas["sync"]]["documents"]) == ["lectures/a.md"]


def failures(log):
    return [ln.strip() for ln in log.getvalue().splitlines() if "fatal" in ln]


def test_failed_parent_blame_is_logged(repo, tmp_path):
    # a sync that restores a deleted document: the path does not exist at the parent,
    # so the overwrite blame there fails for real (no monkeypatch)
    repo, _shas = repo
    git(repo, "rm", "-q", "lectures/b.md")
    commit(repo, "Remove b", "2025-03-01T00:00:00+00:00")
    write(repo, "lectures/b.md", "# 讲座乙\n\n乙的恢复段落。\n")
    sha = commit(repo, "[translation-sync] restore b", "2025-03-10T00:00:00+00:00")
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    got = failures(log)
    assert len(got) == 1
    assert got[0].startswith(f"lectures/b.md @ {sha[:7]}: git blame ")
    assert "no such path lectures/b.md" in got[0]


B_LONG = "# 讲座乙\n\n乙的同步段落。\n\n第二段。\n\n第三段。\n\n第四段。\n\n第五段。\n"


def rename_b_to_c(repo, msg, who=ENGINE):
    """Expand b.md in a sync, then rename it to c.md and rewrite one prose line in one commit."""
    write(repo, "lectures/b.md", B_LONG)
    commit(repo, "[translation-sync] expand b", "2025-02-15T00:00:00+00:00")
    git(repo, "mv", "lectures/b.md", "lectures/c.md")
    write(repo, "lectures/c.md", B_LONG.replace("第三段。", "第三段已改写。"))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg, date="2025-03-01T00:00:00+00:00", who=who)
    return git(repo, "rev-parse", "HEAD")


def test_rename_sync_diffs_and_blames_the_previous_path(repo, tmp_path):
    repo, _shas = repo
    sha = rename_b_to_c(repo, "[translation-sync] rename b to c")
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    assert failures(log) == []
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").read_text(encoding="utf-8").splitlines()]
    row = next(r for r in rows if r["document"] == "lectures/c.md" and r["sha"] == sha)
    assert row["tier"] == "ai-sync"
    # only the rewritten line counts, not the whole file
    assert (row["prose_adds"], row["prose_dels"]) == (1, 1)
    ow = json.loads((tmp_path / "out" / "overwrites.json").read_text(encoding="utf-8"))
    # the replaced line was last written by the expanding sync
    assert ow[sha]["documents"]["lectures/c.md"]["prose_deleted_by_prior_tier"] == {"ai-sync": 1}


def test_rename_by_a_person_pairs_only_the_changed_line(repo, tmp_path):
    repo, _shas = repo
    sha = rename_b_to_c(repo, "Rename b to c", who=("Someone", "someone@example.org"))
    scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    pairs = [json.loads(ln) for ln in (tmp_path / "out" / "pairs.jsonl").read_text(encoding="utf-8").splitlines()]
    mine = [(p["before"], p["after"]) for p in pairs if p["sha"] == sha[:8]]
    assert mine == [("第三段。", "第三段已改写。")]


def test_failed_state_timeline_show_is_logged(repo, tmp_path):
    # the state file's deletion is in its history; reading it there fails, and the
    # log names the document as well as the state file
    repo, _shas = repo
    (repo / ".translate" / "state" / "a.md.yml").unlink()
    sha = commit(repo, "Drop a's state file", "2025-03-01T00:00:00+00:00")
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    got = failures(log)
    assert len(got) == 1
    assert got[0].startswith(f"lectures/a.md (state file .translate/state/a.md.yml) @ {sha[:7]}: git show ")


def test_failed_source_log_range_is_logged(repo, tmp_path):
    repo, _shas = repo
    src = tmp_path / "source"
    src.mkdir()
    git(src, "init", "-q")
    write(src, "lectures/b.md", "# B\n\nEnglish.\n")
    commit(src, "Source", "2025-01-01T00:00:00+00:00")
    # a source-sha the source repository does not have
    write(repo, ".translate/state/b.md.yml", "model: beta\ntool-version: 2.1\nsource-sha: 0123456789abcdef\n")
    commit(repo, "Record a bad source-sha", "2025-03-01T00:00:00+00:00")
    cfg = make_cfg(repo)
    cfg.source.repo = str(src)
    log = io.StringIO()
    run_docs = scan(cfg, tmp_path / "out", log=log)
    assert run_docs["translated"] == 2
    got = failures(log)
    assert len(got) == 1
    assert got[0].startswith("lectures/b.md @ 0123456: git log ")
    docs = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))
    assert docs["lectures/b.md"]["source"]["pending_commits"] is None


def test_pure_rename_by_a_roster_person_is_not_a_human_touch(repo, tmp_path):
    repo, _shas = repo
    roster = tmp_path / "roster.yml"
    roster.write_text("people:\n  - id: ed\n    role: editor\n    emails: [ed@example.org]\n", encoding="utf-8")
    git(repo, "mv", "lectures/b.md", "lectures/c.md")
    git(repo, "commit", "-q", "-m", "Rename b to c", date="2025-03-01T00:00:00+00:00", who=("Ed", "ed@example.org"))
    sha = git(repo, "rev-parse", "HEAD")
    cfg = make_cfg(repo)
    cfg.people.roster = str(roster)
    scan(cfg, tmp_path / "out", log=io.StringIO())
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").read_text(encoding="utf-8").splitlines()]
    row = next(r for r in rows if r["document"] == "lectures/c.md" and r["sha"] == sha)
    assert row["tier"] == "human-editor"
    # a rename changes no prose, so it is not a touch
    assert (row["prose_adds"], row["prose_dels"]) == (0, 0)
    d = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/c.md"]
    assert d["first_human_touch"] is None
    assert d["review_state"] == "machine-only"


def test_failed_parent_blame_keeps_churn(repo, tmp_path, monkeypatch):
    # as docs/method.md says: the sync's prose churn is counted, only its overwrite evidence is lost
    repo, shas = repo
    real = scan_mod.blame_lines

    def flaky(r, rev, path):
        if rev == shas["sync"] + "^" and path == "lectures/b.md":
            raise GitError(f"git blame {rev} -- {path}: fatal: simulated")
        return real(r, rev, path)

    monkeypatch.setattr(scan_mod, "blame_lines", flaky)
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    assert [ln.split(": git ")[0] for ln in failures(log)] == [f"lectures/b.md @ {shas['sync'][:7]}"]
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").read_text(encoding="utf-8").splitlines()]
    row = next(r for r in rows if r["sha"] == shas["sync"] and r["document"] == "lectures/b.md")
    assert (row["prose_adds"], row["prose_dels"]) == (1, 1)
    ow = json.loads((tmp_path / "out" / "overwrites.json").read_text(encoding="utf-8"))
    assert list(ow[shas["sync"]]["documents"]) == ["lectures/a.md"]
