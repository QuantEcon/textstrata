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


def test_failed_git_show_is_logged(repo, tmp_path, monkeypatch):
    repo, shas = repo
    real = git_mod._show_cached

    def flaky(r, sha, path):
        if sha == shas["translation"] and path == "lectures/b.md":
            return "", f"git show {sha}:{path}: fatal: simulated\n"
        return real(r, sha, path)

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

    def flaky(r, sha, path):
        if sha == shas["sync"] and path == "lectures/b.md":
            raise GitError(f"git diff -U0 {sha}^ {sha} -- {path}: fatal: simulated")
        return real(r, sha, path)

    monkeypatch.setattr(scan_mod, "diff_u0", flaky)
    log = io.StringIO()
    scan(make_cfg(repo), tmp_path / "out", log=log)
    lines = [ln.strip() for ln in log.getvalue().splitlines() if "git diff" in ln]
    sha = shas["sync"]
    assert lines == [f"lectures/b.md @ {sha[:7]}: git diff -U0 {sha}^ {sha} -- lectures/b.md: fatal: simulated"]
    # the gap is real: b.md's sync contributes no overwrite evidence
    ow = json.loads((tmp_path / "out" / "overwrites.json").read_text(encoding="utf-8"))
    assert list(ow[shas["sync"]]["documents"]) == ["lectures/a.md"]
