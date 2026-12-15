"""The state-file baseline strategy against a synthetic engine-era repository.

The fixture reproduces the shapes observed in lecture-python-programming.zh-cn:
a document and its state file landing in one commit (the `translate init` case),
the pair landing as adjacent single-file commits (the autodiff case), and a
document with no state file at all.
"""
import json
import os
import subprocess
import sys
from datetime import datetime

import pytest

from textstrata.config import Config, ProseConfig
from textstrata.git import file_history
from textstrata.prose import Prose
from textstrata.scan import engine_version_at, scan, state_timeline, translation_moment


def git(repo, *args, date=None):
    env = dict(os.environ,
               GIT_AUTHOR_NAME="Engine", GIT_AUTHOR_EMAIL="engine@example.org",
               GIT_COMMITTER_NAME="Engine", GIT_COMMITTER_EMAIL="engine@example.org",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, msg, date):
    git(repo, "add", "-A")
    git(repo, "commit", "-m", msg, date=date)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def engine_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lectures").mkdir(parents=True)
    (repo / ".translate" / "state").mkdir(parents=True)
    git(repo, "init", "-q")
    # a.md: document and state file in one commit
    (repo / "lectures" / "a.md").write_text("# 讲座甲\n\n这是机器翻译的第一稿。\n", encoding="utf-8")
    (repo / ".translate" / "state" / "a.md.yml").write_text(
        "mode: NEW\nmodel: alpha-1\ntool-version: 0.1.0\n", encoding="utf-8")
    shas = {"init": commit(repo, "Initial translation via translate init", "2026-03-20T10:00:00Z")}
    # b.md: document first, state file one second later (the autodiff shape)
    (repo / "lectures" / "b.md").write_text("# 讲座乙\n\n另一篇机器初稿。\n", encoding="utf-8")
    shas["b_doc"] = commit(repo, "Update translation: lectures/b.md", "2026-04-09T04:40:27+00:00")
    (repo / ".translate" / "state" / "b.md.yml").write_text(
        "mode: NEW\nmodel: beta-1\ntool-version: 0.1.5\n", encoding="utf-8")
    shas["b_state"] = commit(repo, "Update translation: .translate/state/b.md.yml", "2026-04-09T04:40:28+00:00")
    # c.md: no state file
    (repo / "lectures" / "c.md").write_text("# 讲座丙\n\n没有状态文件的文稿。\n", encoding="utf-8")
    shas["c_doc"] = commit(repo, "Add c.md by hand", "2026-05-01T09:00:00Z")
    # a later sync touches a.md and its state file: must not move a.md's moment
    (repo / "lectures" / "a.md").write_text(
        "# 讲座甲\n\n这是机器重新同步的稿子。\n\ny = 2\n", encoding="utf-8")
    (repo / ".translate" / "state" / "a.md.yml").write_text(
        "mode: UPDATE\nmodel: alpha-2\ntool-version: 0.2.0\n", encoding="utf-8")
    shas["sync"] = commit(repo, "[translation-sync] resync a.md", "2026-06-01T09:00:00Z")
    # two editor-shaped commits (non-bot, non-sync, off-roster -> ai-assisted),
    # one purely additive and one purely deletive, so every line is unpaired:
    # a prose line and a code line arrive, then a code line leaves
    (repo / "lectures" / "a.md").write_text(
        "# 讲座甲\n\n这是机器重新同步的稿子。\n\ny = 2\n\n新增的一段人写文字。\n\nx = 1\n", encoding="utf-8")
    shas["edit"] = commit(repo, "Edit a.md by hand", "2026-07-01T09:00:00Z")
    (repo / "lectures" / "a.md").write_text(
        "# 讲座甲\n\n这是机器重新同步的稿子。\n\n新增的一段人写文字。\n\nx = 1\n", encoding="utf-8")
    shas["edit2"] = commit(repo, "Drop the scratch code line", "2026-07-02T09:00:00Z")
    return repo, shas


def make_cfg(repo, overrides=None):
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.baseline.strategy = "state-file"
    cfg.baseline.overrides = overrides or {}
    cfg.machine.state_dir = ".translate/state"
    return cfg


def moment(cfg, repo, doc):
    return translation_moment(cfg, repo, Prose(ProseConfig()), doc, file_history(repo, doc), sys.stderr)


def same_instant(date, expected):
    # git renders %aI's UTC offset as either Z or +00:00 depending on version;
    # compare instants, not strings
    return datetime.fromisoformat(date) == datetime.fromisoformat(expected)


def test_state_file_moments(engine_repo, capsys):
    repo, shas = engine_repo
    cfg = make_cfg(repo)
    # same-commit case: the moment is the state file's creating commit
    sha, date = moment(cfg, repo, "lectures/a.md")
    assert sha == shas["init"] and same_instant(date, "2026-03-20T10:00:00+00:00")
    # adjacent-commit case: the state-creating commit is not in the document's
    # history; the moment falls back to the document revision just before it
    assert moment(cfg, repo, "lectures/b.md")[0] == shas["b_doc"]
    # no state file: untranslated, and the log says so
    assert moment(cfg, repo, "lectures/c.md") == (None, None)
    assert "no state file" in capsys.readouterr().err


def test_override_beats_state_file(engine_repo):
    repo, shas = engine_repo
    cfg = make_cfg(repo, overrides={"lectures/c.md": shas["c_doc"][:7]})
    sha, date = moment(cfg, repo, "lectures/c.md")
    assert sha == shas["c_doc"] and same_instant(date, "2026-05-01T09:00:00+00:00")


def test_override_without_match_is_ignored(engine_repo, capsys):
    repo, shas = engine_repo
    # an override that matches no commit is ignored and reported: the state-file rule decides
    cfg = make_cfg(repo, overrides={"lectures/a.md": "deadbeef"})
    assert moment(cfg, repo, "lectures/a.md")[0] == shas["init"]
    err = capsys.readouterr().err
    assert "baseline override deadbeef matches no commit in its history and is ignored" in err
    assert "state-file rule decides" in err
    # where the rule finds no moment either, the document is untranslated as with no override
    cfg = make_cfg(repo, overrides={"lectures/c.md": "deadbeef"})
    assert moment(cfg, repo, "lectures/c.md") == (None, None)


def test_ambiguous_baseline_override_is_ignored(engine_repo, capsys):
    """A prefix matching several commits of the history decides nothing: the strategy does."""
    from dataclasses import replace
    repo, shas = engine_repo
    prefix = shas["sync"][:7]
    cfg = make_cfg(repo, overrides={"lectures/a.md": prefix})
    hist = file_history(repo, "lectures/a.md")
    prose = Prose(ProseConfig())
    # unambiguous: the override moves the moment from the state file's commit to the sync
    assert translation_moment(cfg, repo, prose, "lectures/a.md", hist, sys.stderr)[0] == shas["sync"]
    # a second commit behind the same prefix (colliding SHAs cannot be made to order, so one
    # is supplied): the override is ignored and the state-file rule decides, as with no override
    twin = replace(next(c for c in hist if c.sha == shas["sync"]), sha=prefix + "0" * 33)
    capsys.readouterr()
    assert translation_moment(cfg, repo, prose, "lectures/a.md", [*hist, twin], sys.stderr)[0] == shas["init"]
    err = capsys.readouterr().err
    assert f"baseline override {prefix} matches 2 commits" in err and "is ignored" in err
    assert "state-file rule decides" in err


def test_ignored_baseline_override_falls_back_to_the_configured_strategy(engine_repo, capsys):
    """c.md has no state file: state-file finds no moment, script-jump finds its first commit."""
    from dataclasses import replace
    repo, shas = engine_repo
    hist = file_history(repo, "lectures/c.md")
    prose = Prose(ProseConfig())
    prefix = shas["c_doc"][:7]
    twin = replace(hist[0], sha=prefix + "0" * 33)
    for override, history in (("deadbeef", hist), (prefix, [*hist, twin])):   # unmatched, ambiguous
        cfg = make_cfg(repo, overrides={"lectures/c.md": override})
        capsys.readouterr()
        assert translation_moment(cfg, repo, prose, "lectures/c.md", history, sys.stderr) == (None, None)
        assert "is ignored; the state-file rule decides" in capsys.readouterr().err
        cfg.baseline.strategy = "script-jump"
        assert translation_moment(cfg, repo, prose, "lectures/c.md", history, sys.stderr)[0] == shas["c_doc"]
        assert "is ignored; the script-jump rule decides" in capsys.readouterr().err


def test_engine_version_at(engine_repo):
    repo, _shas = engine_repo
    revs = state_timeline(repo, ".translate/state", "lectures/a.md")
    assert [r[1]["model"] for r in revs] == ["alpha-1", "alpha-2"]
    # a record written seconds after the commit is that sync's own record
    assert engine_version_at(revs, "2026-06-01T08:59:59Z")["model"] == "alpha-2"
    # a commit long before the next record wrote no state: the record last in force applies
    assert engine_version_at(revs, "2026-05-01T00:00:00Z")["model"] == "alpha-1"
    # a commit after the last revision likewise
    assert engine_version_at(revs, "2026-07-01T00:00:00Z")["model"] == "alpha-2"
    # a commit before the state file existed has no record
    assert engine_version_at(revs, "2026-01-01T00:00:00Z") == {}
    assert engine_version_at([], "2026-07-01T00:00:00Z") == {}
    assert state_timeline(repo, ".translate/state", "lectures/c.md") == []


def test_engine_strata_in_scan(engine_repo, tmp_path):
    repo, shas = engine_repo
    cfg = make_cfg(repo)
    cfg.machine.sync = [r"\[translation-sync\]", "^Update translation: "]
    with open(os.devnull, "w") as devnull:
        run = scan(cfg, tmp_path / "out", log=devnull)
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").open(encoding="utf-8")]
    by = {(r["document"], r["sha"]): r for r in rows}
    # same-commit mode: the sync is stamped with the record it wrote
    sync = by[("lectures/a.md", shas["sync"])]
    assert sync["tier"] == "ai-sync"
    assert (sync["engine_model"], sync["engine_tool_version"]) == ("alpha-2", "0.2.0")
    # b.md's translation moment is sync-signed ("Update translation: ..."): it is the
    # initial draft, ai-initial (#18 option A), and keeps the stamp from the state file
    # written seconds later (adjacent-commit mode)
    bdoc = by[("lectures/b.md", shas["b_doc"])]
    assert bdoc["tier"] == "ai-initial"
    assert (bdoc["engine_model"], bdoc["engine_tool_version"]) == ("beta-1", "0.1.5")
    # every initial draft with a state record at its date is stamped, signed or not
    init = by[("lectures/a.md", shas["init"])]
    assert (init["tier"], init["engine_model"], init["engine_tool_version"]) == ("ai-initial", "alpha-1", "0.1.0")
    # c.md has no state file (untranslated under state-file): nothing to stamp
    assert by[("lectures/c.md", shas["c_doc"])]["engine_model"] is None
    # per-version totals, ordered by first appearance: re-syncs in sync_commits, initial
    # drafts in initial_commits, so a version that only drafted still appears
    assert [(s["model"], s["tool_version"], s["sync_commits"], s["initial_commits"])
            for s in run["engine_strata"]] == [
        ("alpha-1", "0.1.0", 0, 1), ("beta-1", "0.1.5", 0, 1), ("alpha-2", "0.2.0", 1, 0)]
    assert run["engine_strata"][0]["prose_churn"] == 0
    # baseline survival: b.md's prose at HEAD is the engine's first draft
    docs = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))
    assert docs["lectures/b.md"]["baseline_survival_pct"] == 100.0


def test_initial_stamp_with_tool_version_only(engine_repo, tmp_path):
    # an initial draft whose state record has `tool-version` but no `model` is stamped
    # and kept in engine_strata (model unrecorded), as a sync with that record would be
    repo, _shas = engine_repo
    (repo / "lectures" / "d.md").write_text("# 讲座丁\n\n只有工具版本的初稿。\n", encoding="utf-8")
    (repo / ".translate" / "state" / "d.md.yml").write_text("mode: NEW\ntool-version: 0.3.0\n", encoding="utf-8")
    d_sha = commit(repo, "Initial translation of d.md", "2026-07-10T09:00:00Z")
    cfg = make_cfg(repo)
    cfg.machine.sync = [r"\[translation-sync\]", "^Update translation: "]
    with open(os.devnull, "w") as devnull:
        run = scan(cfg, tmp_path / "out", log=devnull)
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").open(encoding="utf-8")]
    d = next(r for r in rows if r["sha"] == d_sha)
    assert (d["tier"], d["engine_model"], d["engine_tool_version"]) == ("ai-initial", None, "0.3.0")
    assert ("unrecorded", "0.3.0", 0, 1) in [(s["model"], s["tool_version"], s["sync_commits"], s["initial_commits"])
                                            for s in run["engine_strata"]]


def test_unpaired_lines_prose_gated(engine_repo, tmp_path):
    repo, shas = engine_repo
    cfg = make_cfg(repo)
    cfg.machine.sync = [r"\[translation-sync\]"]
    with open(os.devnull, "w") as devnull:
        scan(cfg, tmp_path / "out", log=devnull)
    pairs = [json.loads(ln) for ln in (tmp_path / "out" / "pairs.jsonl").open(encoding="utf-8")]
    mine = [p for p in pairs if p["sha"] in (shas["edit"][:8], shas["edit2"][:8])]
    got = {(p["category"], p["after"] or p["before"]) for p in mine}
    # a prose line arriving is an addition; code arriving or leaving is code-or-markup
    assert ("addition", "新增的一段人写文字。") in got
    assert ("code-or-markup", "x = 1") in got
    assert ("code-or-markup", "y = 2") in got
    assert all(p["taxonomy"] == "formatting" for p in mine if p["category"] == "code-or-markup")
    assert not any(p["category"] == "deletion" for p in mine)


def test_heading_comment_in_code_cell(tmp_path):
    # a column-0 `## ` comment inside a code cell is a code label; the same shape
    # outside the fence is a heading, i.e. prose. Comments open and close the cell, and
    # a heading follows the closer directly, so an off-by-one line lookup fails.
    repo = tmp_path / "repo"
    (repo / "lectures").mkdir(parents=True)
    (repo / ".translate" / "state").mkdir(parents=True)
    git(repo, "init", "-q")
    doc = repo / "lectures" / "d.md"
    before = ("# 讲座丁\n\n## Draw the plot\n\n这是机器翻译的第一稿。\n\n"
              "```{code-cell} ipython3\n## First step\nx = 1\n## Draw the plot\n```\n## Results\n\n结果。\n")
    doc.write_text(before, encoding="utf-8")
    (repo / ".translate" / "state" / "d.md.yml").write_text("model: alpha-1\n", encoding="utf-8")
    commit(repo, "Initial translation via translate init", "2026-03-20T10:00:00Z")
    after = (before.replace("## Draw the plot", "## 画图").replace("## First step", "## 第一步")
             .replace("## Results", "## 结果"))
    doc.write_text(after, encoding="utf-8")
    sha = commit(repo, "Translate the plot labels", "2026-04-01T10:00:00Z")
    # the old side governs: a commit that removes the fence around an untranslated
    # comment and translates it reads the line as it was, inside the cell
    doc.write_text(after + "\n```{code-cell} ipython3\ny = 2\n## Old comment\ny = 3\n```\n",
                   encoding="utf-8")
    commit(repo, "Add a cell", "2026-04-02T10:00:00Z")
    doc.write_text(after + "\ny = 2\n## 旧注释\ny = 3\n", encoding="utf-8")
    unfence = commit(repo, "Unfence and translate", "2026-04-03T10:00:00Z")
    cfg = make_cfg(repo)
    cfg.prose.code_patterns = [r"^\s*[@#]", r"[=\[\]]"]
    with open(os.devnull, "w") as devnull:
        scan(cfg, tmp_path / "out", log=devnull)
    pairs = [json.loads(ln) for ln in (tmp_path / "out" / "pairs.jsonl").open(encoding="utf-8")]
    # in file order: heading (line 3), the cell's first and last lines (8, 10), the
    # heading right after the closer (12)
    got = [(p["before"], p["category"]) for p in pairs if p["sha"] == sha[:8]]
    assert [b for b, _c in got] == ["## Draw the plot", "## First step", "## Draw the plot", "## Results"]
    cats = [c for _b, c in got]
    assert cats[0] not in ("localise-code-label", "code-or-markup")
    assert cats[1] == cats[2] == "localise-code-label"
    assert cats[3] not in ("localise-code-label", "code-or-markup")
    assert {p["before"]: p["category"] for p in pairs if p["sha"] == unfence[:8]}["## Old comment"] \
        == "localise-code-label"


def test_trailers_from_git_and_coauthor_credit(tmp_path):
    from textstrata.git import commit_meta
    repo = tmp_path / "repo"
    (repo / "lectures").mkdir(parents=True)
    git(repo, "init", "-q")
    doc = repo / "lectures" / "a.md"
    doc.write_text("# 讲座\n\n机器翻译的第一稿。\n", encoding="utf-8")
    commit(repo, "Translate", "2026-01-01T00:00:00Z")
    # a body line shaped like a trailer is not a trailer; the final block is
    doc.write_text("# 讲座\n\n人工修订的第一稿。\n", encoding="utf-8")
    msg = ("Edit a.md\n\nNote: see below\nAI-Assisted: maybe\n\nmore prose here.\n\n"
           "Co-authored-by: Tr <tr@example.org>\nAssisted-by: none\n")
    sha = commit(repo, msg, "2026-02-01T00:00:00Z")
    t = commit_meta(repo, sha).trailers
    assert t == {"co-authored-by": ["Tr <tr@example.org>"], "assisted-by": ["none"]}
    # the scan credits the roster co-author's id in human_ids, not the committer's name
    roster = tmp_path / "roster.yml"
    roster.write_text("people:\n  - {id: tr, role: translator, emails: [tr@example.org]}\n", encoding="utf-8")
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.people.roster = str(roster)
    cfg.disclosure.trailers = ["AI-Assisted", "Assisted-by"]
    with open(os.devnull, "w") as devnull:
        scan(cfg, tmp_path / "out", log=devnull)
    rows = [json.loads(ln) for ln in (tmp_path / "out" / "commits.jsonl").open(encoding="utf-8")]
    assert {r["sha"]: r["tier"] for r in rows}[sha] == "human-translator"
    docs = json.loads((tmp_path / "out" / "documents.json").read_text(encoding="utf-8"))
    assert docs["lectures/a.md"]["human_ids"] == ["tr"]


def test_mixed_final_paragraph_trailers(tmp_path):
    """A final paragraph mixing a read trailer with free text still yields the trailer."""
    from textstrata.git import commit_meta
    from textstrata.roster import Person, Roster
    from textstrata.tiers import TierContext
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.disclosure.trailers = ["AI-Assisted", "Assisted-by"]
    cfg.disclosure.coauthors = [r"^noreply@anthropic\.com$"]
    roster = Roster()
    r = Person(id="r", role="editor", emails=["r@uni.edu"])
    roster.people, roster.by_email, roster.by_handle = [r], {"r@uni.edu": r}, {"r": r}
    ctx = TierContext(cfg, roster)

    def tier(msg, author):
        (repo / "f.txt").write_text(msg, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", f"--author={author}", "-m", msg, date="2026-01-01T00:00:00Z")
        c = commit_meta(repo, git(repo, "rev-parse", "HEAD"), ctx.trailer_keys)
        return ctx.classify(c, None, False), c

    roster_author, other = "R <r@uni.edu>", "M <m@example.org>"
    # disclosure followed by free text: still disclosed
    t, c = tier("Edit\n\nAssisted-by: Claude Code\nReviewed with Jane in the meeting.\n", roster_author)
    assert t == "ai-assisted" and c.trailers == {"assisted-by": ["Claude Code"]}
    # AI co-author followed by a "See URL" line: still an AI co-author
    t, _ = tier("Edit\n\nCo-authored-by: Claude <noreply@anthropic.com>\nSee https://github.com/x/y/pull/3\n",
                roster_author)
    assert t == "ai-assisted"
    # non-roster author with a roster co-author and free text: the co-author is credited
    t, _ = tier("Edit\n\nCo-authored-by: R <r@uni.edu>\nSuggestions from the review meeting.\n", other)
    assert t == "human-editor"
    # a co-author line in a middle paragraph (a squash body) is not a trailer
    t, c = tier("Squash\n\n* fix terms\n\nCo-authored-by: R <r@uni.edu>\n\n* tidy\n", other)
    assert c.trailers == {} and t == "ai-assisted"


def test_unmatched_overrides_in_scan_log(engine_repo, tmp_path):
    repo, shas = engine_repo
    ov = tmp_path / "ov.yml"
    ov.write_text(f"overrides:\n  deadbee: seed\n  '{shas['edit'][:7]}': human-editor\n", encoding="utf-8")
    cfg = make_cfg(repo, overrides={"lectures/c.md": "0000000"})
    cfg.overrides_file = str(ov)
    log = tmp_path / "log.txt"
    with log.open("w", encoding="utf-8") as fh:
        scan(cfg, tmp_path / "out", log=fh)
    text = log.read_text(encoding="utf-8")
    assert "override deadbee matches no commit" in text
    assert "lectures/c.md: baseline override 0000000 matches no commit" in text
    assert shas["edit"][:7] not in text


def test_ambiguous_override_ignored_in_scan(engine_repo, tmp_path, monkeypatch):
    """A prefix shared with any other reachable commit decides nothing, and the log says so."""
    import textstrata.scan as scan_mod
    repo, shas = engine_repo
    prefix = shas["edit"][:7]
    ov = tmp_path / "ov.yml"
    ov.write_text(f"overrides:\n  '{prefix}': human-editor\n", encoding="utf-8")

    def tier_and_log(out):
        cfg = make_cfg(repo)
        cfg.overrides_file = str(ov)
        log = tmp_path / f"{out}.txt"
        with log.open("w", encoding="utf-8") as fh:
            scan(cfg, tmp_path / out, log=fh)
        rows = [json.loads(ln) for ln in (tmp_path / out / "commits.jsonl").read_text(encoding="utf-8").splitlines()]
        return next(r["tier"] for r in rows if r["sha"] == shas["edit"]), log.read_text(encoding="utf-8")

    tier, text = tier_and_log("plain")
    assert tier == "human-editor" and prefix not in text
    # a second reachable commit behind the same prefix (one no followed history contains,
    # as a merge would be): colliding SHAs cannot be made to order, so it is supplied
    twin = prefix + "0" * 33
    real = scan_mod.all_commits
    monkeypatch.setattr(scan_mod, "all_commits", lambda r: [*real(r), twin])
    tier, text = tier_and_log("ambiguous")
    assert tier != "human-editor"
    assert f"override {prefix} matches 2 commits" in text and "is ignored" in text


def test_history_not_walked_without_overrides(engine_repo, tmp_path, monkeypatch):
    """Ambiguity needs every reachable commit only when there are per-commit overrides."""
    import textstrata.scan as scan_mod
    repo, _shas = engine_repo

    def refuse(_repo):
        raise AssertionError("all_commits walked without per-commit overrides")

    monkeypatch.setattr(scan_mod, "all_commits", refuse)
    with open(os.devnull, "w") as devnull:
        scan(make_cfg(repo), tmp_path / "out", log=devnull)


def test_baseline_override_outside_files_logged(engine_repo, tmp_path):
    repo, shas = engine_repo
    cfg = make_cfg(repo, overrides={"lectures/typo.md": shas["init"][:7]})
    log = tmp_path / "log.txt"
    with log.open("w", encoding="utf-8") as fh:
        scan(cfg, tmp_path / "out", log=fh)
    assert "lectures/typo.md: baseline override for a document not in `files`" in log.read_text(encoding="utf-8")


def test_cli_reports_bad_overrides_file(engine_repo, tmp_path, capsys):
    from textstrata.cli import main
    repo, _shas = engine_repo
    (tmp_path / "ov.yml").write_text("overrides:\n  0123456: seed\n", encoding="utf-8")
    cfg = tmp_path / "c.yml"
    cfg.write_text(f"name: t\nrepo: {repo}\noverrides: ov.yml\n", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["scan", "-q", str(cfg), "-o", str(out)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("config error: ") and "quote it" in err
    assert not out.exists()   # nothing written
