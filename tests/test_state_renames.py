"""A renamed document keeps its engine record: state files under earlier names are read."""
import io
import json
import os
import subprocess
from datetime import datetime

import pytest

from textstrata.config import Config
from textstrata.git import file_history
from textstrata.scan import scan, state_file

ENGINE = ("Engine", "engine@example.org")
PERSON = ("Someone", "someone@example.org")
STATE = ".translate/state"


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


DOC = "# 讲座甲\n\n第一段。\n\n第二段。\n\n第三段。\n\n第四段。\n\n第五段。\n"


@pytest.fixture
def source(tmp_path):
    src = tmp_path / "source"
    src.mkdir()
    git(src, "init", "-q")
    write(src, "lectures/z.md", "# Z\n\nEnglish.\n")
    first = commit(src, "Source", "2025-01-01T00:00:00+00:00")
    write(src, "lectures/z.md", "# Z\n\nEnglish, revised.\n")
    commit(src, "Revise source", "2025-04-01T00:00:00+00:00")
    return src, first


@pytest.fixture
def repo(tmp_path, source):
    _src, source_sha = source
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    shas = {}
    write(repo, "lectures/a.md", "# A\n\nEnglish seed.\n")
    commit(repo, "Seed", "2025-01-01T00:00:00+00:00")
    # the engine translates a.md and writes its record under that name
    write(repo, "lectures/a.md", DOC)
    write(repo, f"{STATE}/a.md.yml", f"model: alpha\ntool-version: 1.0\nsource-sha: {source_sha}\n")
    shas["translation"] = commit(repo, "Machine translation", "2025-01-10T00:00:00+00:00")
    write(repo, "lectures/a.md", DOC.replace("第二段。", "第二段同步。"))
    write(repo, f"{STATE}/a.md.yml", f"model: alpha\ntool-version: 1.1\nsource-sha: {source_sha}\n")
    shas["sync1"] = commit(repo, "[translation-sync] a", "2025-02-01T00:00:00+00:00")
    # a person renames the document; the engine keeps the old state-file name
    git(repo, "mv", "lectures/a.md", "lectures/z.md")
    shas["rename"] = commit(repo, "Rename a to z", "2025-02-15T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/z.md", DOC.replace("第二段。", "第二段同步。").replace("第四段。", "第四段同步。"))
    write(repo, f"{STATE}/a.md.yml", f"model: alpha\ntool-version: 1.2\nsource-sha: {source_sha}\n")
    shas["sync2"] = commit(repo, "[translation-sync] z", "2025-03-01T00:00:00+00:00")
    return repo, shas


def make_cfg(repo, strategy="script-jump", source=None):
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.machine.sync = [r"\[translation-sync\]"]
    cfg.machine.state_dir = STATE
    cfg.baseline.strategy = strategy
    if source is not None:
        cfg.source.repo = str(source)
    return cfg


def rows(out):
    return [json.loads(ln) for ln in (out / "commits.jsonl").read_text(encoding="utf-8").splitlines()]


def test_lookup_falls_back_to_earlier_names(repo):
    repo, _shas = repo
    hist = file_history(repo, "lectures/z.md")
    assert state_file(repo, STATE, "lectures/z.md", hist) == f"{STATE}/a.md.yml"
    # no history to follow: the current-name path, as before
    assert state_file(repo, STATE, "lectures/z.md") == f"{STATE}/z.md.yml"


def test_renamed_document_keeps_stamps_moment_and_freshness(repo, source, tmp_path):
    repo, shas = repo
    src, source_sha = source
    log = io.StringIO()
    scan(make_cfg(repo, "state-file", src), tmp_path / "out", log=log)
    assert "no state file" not in log.getvalue()
    stamps = {r["sha"]: (r["engine_model"], r["engine_tool_version"])
              for r in rows(tmp_path / "out") if r["tier"] == "ai-sync"}
    # syncs before and after the rename are stamped from the record under the old name
    assert stamps == {shas["sync1"]: ("alpha", "1.1"), shas["sync2"]: ("alpha", "1.2")}
    d = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/z.md"]
    # the state-file translation moment is the old-name state file's creation
    assert d["translation_sha"] == shas["translation"]
    assert datetime.fromisoformat(d["translation_date"]) == datetime.fromisoformat("2025-01-10T00:00:00+00:00")
    # freshness reads the same record
    assert d["source"]["source_sha"] == source_sha
    assert d["source"]["tool_version"] == "1.2"
    assert d["source"]["pending_commits"] == 1


def test_current_name_wins_when_it_exists(repo, tmp_path):
    repo, shas = repo
    write(repo, "lectures/z.md", (repo / "lectures/z.md").read_text(encoding="utf-8").replace("第五段。", "第五段同步。"))
    write(repo, f"{STATE}/z.md.yml", "model: zeta\ntool-version: 9.0\n")
    sha = commit(repo, "[translation-sync] z under its new name", "2025-03-10T00:00:00+00:00")
    assert state_file(repo, STATE, "lectures/z.md", file_history(repo, "lectures/z.md")) == f"{STATE}/z.md.yml"
    scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    stamps = {r["sha"]: (r["engine_model"], r["engine_tool_version"])
              for r in rows(tmp_path / "out") if r["tier"] == "ai-sync" and r["document"] == "lectures/z.md"}
    # the old-name record is not consulted at all once the current name has one
    assert stamps[shas["sync1"]] == (None, None)
    assert stamps[sha] == ("zeta", "9.0")
