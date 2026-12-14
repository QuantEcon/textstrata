"""Scan artefacts do not depend on git configuration (user, system or repository-local)."""
import json
import os
import subprocess

import pytest

from textstrata import git as G
from textstrata.config import Config
from textstrata.scan import scan


def git(repo, *args, date=None, author=("Engine", "engine@example.org")):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1],
               GIT_COMMITTER_NAME=author[0], GIT_COMMITTER_EMAIL=author[1],
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, msg, date, **kw):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg, date=date, **kw)
    return git(repo, "rev-parse", "HEAD")


def build(repo):
    (repo / "lectures").mkdir(parents=True)
    git(repo, "init", "-q")
    a = repo / "lectures" / "a.md"
    a.write_text("# Lecture\n\nEnglish seed text.\n\n```python\nx = 1\n```\n", encoding="utf-8")
    # a non-ASCII document name: quoted by default in ls-files and numstat
    (repo / "lectures" / "讲座.md").write_text("# 讲座\n\n第一稿的文字。\n", encoding="utf-8")
    commit(repo, "Seed", "2026-01-01T00:00:00Z")
    a.write_text("# 讲座\n\n机器翻译的第一稿，内容很长。\n\n第二段的文字。\n\n"
                 "```python\nx = 1\n```\n\n第三段的文字。\n", encoding="utf-8")
    commit(repo, "Translate", "2026-02-01T00:00:00Z")
    # a rename followed by edits from a non-ASCII author (log output encoding)
    git(repo, "mv", "lectures/a.md", "lectures/b.md")
    commit(repo, "Rename", "2026-02-15T00:00:00Z")
    b = repo / "lectures" / "b.md"
    b.write_text("# 讲座\n\n人工修订的第一稿，内容很长。\n\n第二段的文字。\n\n"
                 "```python\nx = 2\n```\n\n第三段的文字，补充了一句。\n", encoding="utf-8")
    edit = commit(repo, "Edit by hand", "2026-03-01T00:00:00Z", author=("Zoë Ñandú", "z@example.org"))
    (repo / "lectures" / "讲座.md").write_text("# 讲座\n\n修订后的文字。\n", encoding="utf-8")
    commit(repo, "Edit the other lecture", "2026-03-02T00:00:00Z")
    return edit


HOSTILE = {
    "color.ui": "always", "color.diff": "always", "diff.algorithm": "patience",
    "core.quotepath": "true", "diff.noprefix": "true", "diff.mnemonicPrefix": "true",
    "diff.interHunkContext": "10", "diff.context": "5", "diff.renames": "copies",
    "diff.renameLimit": "1", "diff.indentHeuristic": "false", "diff.external": "echo hijacked",
    "diff.hostile.textconv": "sed s/的/地/g", "diff.hostile.binary": "true",
    "log.showRoot": "false", "log.showSignature": "true", "log.decorate": "full",
    "i18n.logOutputEncoding": "ISO-8859-1", "blame.markUnblamableLines": "true",
    "blame.markIgnoredLines": "true", "core.attributesFile": "/nonexistent",
    "core.bigFileThreshold": "1", "log.follow": "true", "diff.orderFile": "/nonexistent/order",
}


def build_source(src):
    """A source repository whose document was edited under its old name, then renamed."""
    (src / "lectures").mkdir(parents=True)
    git(src, "init", "-q")
    (src / "lectures" / "x.md").write_text("one\n", encoding="utf-8")
    first = commit(src, "Source A", "2026-01-01T00:00:00Z")
    (src / "lectures" / "x.md").write_text("one\ntwo\n", encoding="utf-8")
    commit(src, "Source edit under the old name", "2026-01-02T00:00:00Z")
    git(src, "mv", "lectures/x.md", "lectures/b.md")
    commit(src, "Source rename", "2026-01-03T00:00:00Z")
    return first


def artefacts(out):
    files = {p.name: p.read_bytes() for p in sorted(out.iterdir())}
    files["run.json"] = b"\n".join(ln for ln in files["run.json"].splitlines() if b'"scanned_at"' not in ln)
    return files


def test_scan_ignores_git_configuration(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    edit = build(repo)
    src = tmp_path / "src"
    first = build_source(src)
    (repo / ".translate" / "state").mkdir(parents=True)
    (repo / ".translate" / "state" / "b.md.yml").write_text(f"source-sha: {first}\n", encoding="utf-8")
    commit(repo, "State file", "2026-03-03T00:00:00Z")
    cfg = Config(name="t", repo=repo, base_dir=repo)
    cfg.source.repo = str(src)
    cfg.machine.state_dir = ".translate/state"
    with open(os.devnull, "w") as devnull:
        scan(cfg, tmp_path / "clean", log=devnull)
        clean = artefacts(tmp_path / "clean")
        # repository-local configuration and attributes
        for k, v in HOSTILE.items():
            git(repo, "config", k, v)
            git(src, "config", k, v)
        # the hostile driver on one document; the other is left to core.bigFileThreshold
        (repo / ".git" / "info" / "attributes").write_text("b.md diff=hostile\n", encoding="utf-8")
        (repo / ".git-blame-ignore-revs").write_text(edit + "\n", encoding="utf-8")
        git(repo, "config", "blame.ignoreRevsFile", ".git-blame-ignore-revs")
        # and user configuration, a configured global file and injected parameters
        user = tmp_path / "gitconfig"
        user.write_text("[color]\n\tui = always\n[diff]\n\talgorithm = histogram\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(user))
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.quotepath")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
        monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
        scan(cfg, tmp_path / "hostile", log=devnull)
    hostile = artefacts(tmp_path / "hostile")
    assert hostile == clean
    # and the clean scan saw what the fixture holds, so a pin that silently breaks both
    # scans alike still fails: the non-ASCII document found, translated, with its history
    docs = json.loads(clean["documents.json"])
    assert sorted(docs) == ["lectures/b.md", "lectures/讲座.md"]
    assert docs["lectures/讲座.md"]["translated"] and docs["lectures/讲座.md"]["n_commits"] == 2
    assert docs["lectures/b.md"]["translated"] and docs["lectures/b.md"]["n_commits"] == 4
    assert edit[:8].encode() in clean["pairs.jsonl"]
    rows = [json.loads(ln) for ln in clean["commits.jsonl"].splitlines()]
    assert {(r["sha"], r["adds"], r["dels"]) for r in rows if r["sha"] == edit} == {(edit, 3, 3)}
    # the source log is not followed across the rename: only the rename is pending
    assert docs["lectures/b.md"]["source"]["pending_subjects"] == ["Source rename"]



def test_safe_directory_forwarded_as_git_resolves_it(tmp_path, monkeypatch):
    """Trust entries are read with includes, resets survive, and every git call gets them."""
    system, user, inc = tmp_path / "system", tmp_path / "user", tmp_path / "included"
    system.write_text("[safe]\n\tdirectory = *\n", encoding="utf-8")
    user.write_text("[safe]\n\tdirectory =\n\tdirectory = /trusted\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(user))
    G.clear_caches()
    try:
        # an empty value resets the list, so `*` must not survive into the forwarded settings
        assert G._safe_directories() == ("*", "", "/trusted")
        inc.write_text("[safe]\n\tdirectory = /included\n", encoding="utf-8")
        user.write_text(f"[include]\n\tpath = {inc}\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
        G.clear_caches()
        assert G._safe_directories() == ("/included",)
        if os.geteuid() != 0:
            pytest.skip("ownership checks need root to chown a repository")
        repo = tmp_path / "repo"
        build(repo)
        git(repo, "config", "diff.hostile.binary", "true")
        (repo / ".git" / "info" / "attributes").write_text("b.md diff=hostile\n", encoding="utf-8")
        subprocess.run(["chown", "-R", "4242:4242", str(repo)], check=True)
        # `*` then a reset: git refuses the foreign-owned repository, and so must the scan
        system.write_text("[safe]\n\tdirectory = *\n", encoding="utf-8")
        user.write_text("[safe]\n\tdirectory =\n\tdirectory = /trusted\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system))
        G.clear_caches()
        with pytest.raises(G.GitError, match="dubious ownership"):
            G.head_sha(repo)
        # trusted through an included file: readable, and the driver query sees the
        # repository's configuration too, so its `binary` setting is pinned off
        inc.write_text(f"[safe]\n\tdirectory = {repo}\n", encoding="utf-8")
        user.write_text(f"[include]\n\tpath = {inc}\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
        G.clear_caches()
        assert G._driver_pins(str(repo)) == ("diff.hostile.binary=false",)
        hist = G.file_history(repo, "lectures/b.md")
        assert [(c.adds, c.dels) for c in hist][-1] == (3, 3)
    finally:
        G.clear_caches()
