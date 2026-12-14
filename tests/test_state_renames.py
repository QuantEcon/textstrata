"""A renamed document keeps its engine record: state files under earlier names are read."""
import io
import json
import os
import subprocess
from datetime import datetime

import pytest

from textstrata.config import Config
from textstrata.git import file_history
from textstrata.scan import read_state, scan, state_names, state_revisions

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


def stamps(out, doc=None):
    return {r["sha"]: (r["engine_model"], r["engine_tool_version"])
            for r in rows(out) if r["tier"] == "ai-sync" and (doc is None or r["document"] == doc)}


def test_lookup_falls_back_to_earlier_names(repo):
    repo, shas = repo
    hist = file_history(repo, "lectures/z.md")
    assert state_names("lectures/z.md", hist) == ["z.md", "a.md"]
    revs = state_revisions(repo, STATE, "lectures/z.md", hist)
    assert {path for path, _c in revs} == {f"{STATE}/a.md.yml"}
    assert [c.sha for _p, c in revs] == [shas["translation"], shas["sync1"], shas["sync2"]]
    # no history to follow: the current name only, which has no state file
    assert state_revisions(repo, STATE, "lectures/z.md") == []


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


def test_current_name_record_follows_earlier_records(repo, tmp_path):
    # the engine starts a record under the new name; the old-name record still dates the earlier syncs
    repo, shas = repo
    write(repo, "lectures/z.md", (repo / "lectures/z.md").read_text(encoding="utf-8").replace("第五段。", "第五段同步。"))
    write(repo, f"{STATE}/z.md.yml", "model: zeta\ntool-version: 9.0\n")
    sha = commit(repo, "[translation-sync] z under its new name", "2025-03-10T00:00:00+00:00")
    scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    assert stamps(tmp_path / "out", "lectures/z.md") == {
        shas["sync1"]: ("alpha", "1.1"), shas["sync2"]: ("alpha", "1.2"), sha: ("zeta", "9.0")}
    # freshness: the newest name with a state file at HEAD, though a.md.yml is still there
    hist = file_history(repo, "lectures/z.md")
    assert read_state(repo, STATE, "lectures/z.md", hist)["model"] == "zeta"


def test_engine_writes_new_name_after_rename(tmp_path):
    # the old record is left behind and the engine writes the new name at the first sync after the rename
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    write(repo, "lectures/a.md", "# A\n\nEnglish seed.\n")
    commit(repo, "Seed", "2025-01-01T00:00:00+00:00")
    write(repo, "lectures/a.md", DOC)
    write(repo, f"{STATE}/a.md.yml", "model: alpha\ntool-version: 1.0\n")
    translation = commit(repo, "Machine translation", "2025-01-10T00:00:00+00:00")
    write(repo, "lectures/a.md", DOC.replace("第二段。", "第二段同步。"))
    write(repo, f"{STATE}/a.md.yml", "model: alpha\ntool-version: 1.1\n")
    sync1 = commit(repo, "[translation-sync] a", "2025-02-01T00:00:00+00:00")
    git(repo, "mv", "lectures/a.md", "lectures/z.md")
    commit(repo, "Rename a to z", "2025-02-15T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/z.md", DOC.replace("第二段。", "第二段同步。").replace("第四段。", "第四段同步。"))
    write(repo, f"{STATE}/z.md.yml", "model: alpha\ntool-version: 1.2\n")
    sync2 = commit(repo, "[translation-sync] z", "2025-03-01T00:00:00+00:00")
    scan(make_cfg(repo, "state-file"), tmp_path / "out", log=io.StringIO())
    # the pre-rename sync keeps its stamp
    assert stamps(tmp_path / "out") == {sync1: ("alpha", "1.1"), sync2: ("alpha", "1.2")}
    d = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))["lectures/z.md"]
    # the moment stays at the original translation, not the first sync under the new name
    assert d["translation_sha"] == translation
    assert datetime.fromisoformat(d["translation_date"]) == datetime.fromisoformat("2025-01-10T00:00:00+00:00")


def test_newest_earlier_name_first(tmp_path):
    # a.md -> b.md -> z.md, with records under both earlier names and none under z.md
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    write(repo, "lectures/a.md", "# A\n\nEnglish seed.\n")
    commit(repo, "Seed", "2025-01-01T00:00:00+00:00")
    write(repo, "lectures/a.md", DOC)
    write(repo, f"{STATE}/a.md.yml", "model: alpha\ntool-version: 1.0\n")
    commit(repo, "Machine translation", "2025-01-10T00:00:00+00:00")
    git(repo, "mv", "lectures/a.md", "lectures/b.md")
    commit(repo, "Rename a to b", "2025-02-01T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/b.md", DOC.replace("第二段。", "第二段同步。"))
    write(repo, f"{STATE}/b.md.yml", "model: beta\ntool-version: 2.0\n")
    sync_b = commit(repo, "[translation-sync] b", "2025-02-10T00:00:00+00:00")
    git(repo, "mv", "lectures/b.md", "lectures/z.md")
    commit(repo, "Rename b to z", "2025-03-01T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/z.md", DOC.replace("第二段。", "第二段同步。").replace("第四段。", "第四段同步。"))
    sync_z = commit(repo, "[translation-sync] z", "2025-03-10T00:00:00+00:00")
    hist = file_history(repo, "lectures/z.md")
    assert state_names("lectures/z.md", hist) == ["z.md", "b.md", "a.md"]
    # both a.md.yml and b.md.yml are at HEAD; the newer name holds the record in force
    assert read_state(repo, STATE, "lectures/z.md", hist)["model"] == "beta"
    scan(make_cfg(repo), tmp_path / "out", log=io.StringIO())
    assert stamps(tmp_path / "out") == {sync_b: ("beta", "2.0"), sync_z: ("beta", "2.0")}


def test_untracked_files_do_not_change_artefacts(repo, source, tmp_path):
    repo, _shas = repo
    src, _source_sha = source
    cfg = make_cfg(repo, "state-file", src)
    scan(cfg, tmp_path / "clean", log=io.StringIO())
    # an untracked file under the new name, and an uncommitted edit to the real record
    write(repo, f"{STATE}/z.md.yml", "model: junk\n")
    write(repo, f"{STATE}/a.md.yml", "model: edited\ntool-version: 0\n")
    scan(cfg, tmp_path / "dirty", log=io.StringIO())
    for name in ("commits.jsonl", "documents.json", "overwrites.json"):
        assert (tmp_path / "dirty" / name).read_bytes() == (tmp_path / "clean" / name).read_bytes(), name


def test_earlier_name_of_another_document_is_skipped(tmp_path):
    # p.md was once intro.md (never engine-tracked); a new intro.md is later translated by the engine
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    write(repo, "lectures/intro.md", "# Intro\n\nEnglish only.\n")
    commit(repo, "Seed intro", "2025-01-01T00:00:00+00:00", who=PERSON)
    git(repo, "mv", "lectures/intro.md", "lectures/p.md")
    commit(repo, "Rename intro to p", "2025-01-02T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/intro.md", "# Intro\n\nEnglish.\n")
    commit(repo, "New intro", "2025-01-03T00:00:00+00:00", who=PERSON)
    write(repo, "lectures/intro.md", "# 介绍\n\n中文段落。\n")
    write(repo, f"{STATE}/intro.md.yml", "model: q\ntool-version: 9\n")
    commit(repo, "Machine translation intro", "2025-01-10T00:00:00+00:00")
    write(repo, "lectures/p.md", "# Intro\n\nEnglish only, edited.\n")
    sync = commit(repo, "[translation-sync] touch p", "2025-02-01T00:00:00+00:00")
    scan(make_cfg(repo, "state-file"), tmp_path / "out", log=io.StringIO())
    docs = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))
    assert docs["lectures/p.md"]["translated"] is False
    assert docs["lectures/intro.md"]["translated"] is True
    assert stamps(tmp_path / "out", "lectures/p.md") == {sync: (None, None)}


def test_read_state_follows_a_new_commit(tmp_path):
    # git reads are cached by revision: HEAD is resolved first, so a second read in the
    # same process after a new commit sees the new record, and a newly added state file
    repo = tmp_path / "fresh"
    repo.mkdir()
    git(repo, "init", "-q")
    write(repo, "lectures/y.md", DOC)
    write(repo, "lectures/z.md", DOC)
    write(repo, f"{STATE}/y.md.yml", "model: alpha\n")
    commit(repo, "Draft", "2025-01-01T00:00:00+00:00")
    assert read_state(repo, STATE, "lectures/y.md")["model"] == "alpha"
    assert read_state(repo, STATE, "lectures/z.md") == {}
    write(repo, f"{STATE}/y.md.yml", "model: beta\n")
    write(repo, f"{STATE}/z.md.yml", "model: gamma\n")
    commit(repo, "Sync", "2025-02-01T00:00:00+00:00")
    assert read_state(repo, STATE, "lectures/y.md")["model"] == "beta"
    assert read_state(repo, STATE, "lectures/z.md")["model"] == "gamma"
