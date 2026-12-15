"""The scan: one pass over a target repository producing the run's artefacts.

    run.json           what was scanned (repo, HEAD, config) and corpus totals
    commits.jsonl      every (document, commit) with its tier and prose churn
    documents.json     per-document stock and flow metrics
    pairs.jsonl        before/after line pairs from non-machine commits, categorised
    substitutions.csv  recurring short replacements (glossary candidates)
    overwrites.json    prose lines each ai-sync commit replaced, by the prior tier
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import json
import re
import statistics
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import __version__
from .config import TIERS, Config, load_overrides
from .git import (
    Commit,
    GitError,
    all_commits,
    blame_lines,
    clear_caches,
    commit_meta,
    diff_u0,
    file_history,
    git_version,
    head_sha,
    log_range,
    ls_files,
    show,
)
from .pairs import (
    CATEGORY_MAP,
    HEADING,
    categorise,
    changed_chars,
    fenced_lines,
    line_pairs,
    mine_substitutions,
    parse_hunks,
)
from .prose import Prose
from .roster import Roster
from .tiers import HUMAN_TIERS, TierContext

PR_RE = re.compile(r"#(\d+)")


@dataclass
class DocResult:
    path: str
    translated: bool
    translation_sha: str | None = None
    translation_date: str | None = None
    n_commits: int = 0
    lines_head: int = 0
    prose_lines_head: int = 0
    composition: dict[str, int] = field(default_factory=dict)        # prose lines by tier at HEAD
    composition_pct: dict[str, float] = field(default_factory=dict)
    baseline_survival_pct: float | None = None                       # == composition_pct[ai-initial]
    similarity_initial_head: float | None = None
    commits_by_tier: dict[str, int] = field(default_factory=dict)
    prose_churn_by_tier: dict[str, int] = field(default_factory=dict)  # prose lines added+deleted
    prose_char_churn_by_tier: dict[str, int] = field(default_factory=dict)  # prose characters added+deleted
    first_human_touch: str | None = None
    last_human_touch: str | None = None
    days_to_first_human_touch: int | None = None
    syncs_since_last_human_touch: int = 0
    review_state: str = "machine-only"                               # machine-only | human-touched | audit-stale
    human_ids: list[str] = field(default_factory=list)               # roster ids (for planning, not publication)
    source: dict = field(default_factory=dict)                       # staleness vs source repo


def git_failed(log, doc: str, sha: str):
    """An `on_error` callback that writes a failed git call to the scan log with its context."""
    def report(err: str) -> None:
        print(f"  {doc} @ {sha[:7]}: {' '.join(err.split())}", file=log)
    return report


def _days(a: str, b: str) -> int:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days


def _sha256(path: Path | None) -> str | None:
    """Content hash of an input file (None when the run had no such file)."""
    if path is None or not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_state(text: str) -> dict[str, str]:
    """action-translation style per-document state file: flat `key: value` YAML."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def state_names(doc: str, hist: list[Commit] | None = None, taken: frozenset[str] = frozenset()) -> list[str]:
    """The names the document's state record may be filed under, newest first.

    The current file name, then the earlier names in its followed history, newest
    first. An earlier name in `taken` (another scanned document's current name) is
    skipped: the record filed under it belongs to that document.
    """
    names = [Path(doc).name]
    for c in reversed(hist or []):
        name = Path(c.path).name
        if name not in names and name not in taken:
            names.append(name)
    return names


def state_revisions(repo: Path, state_dir: str, doc: str, hist: list[Commit] | None = None,
                    taken: frozenset[str] = frozenset()) -> list[tuple[str, Commit]]:
    """(state-file path, revision) for the document's merged state record, oldest first.

    The revisions of the newest name that has a state file in git, preceded by each
    earlier name's revisions dated before the first revision taken from the next-newer
    name. For a document that was never renamed this is the state file's history.
    """
    base = state_dir.rstrip("/") + "/"
    merged: list[tuple[str, Commit]] = []
    cutoff: datetime | None = None
    for name in state_names(doc, hist, taken):
        path = base + name + ".yml"
        revs = file_history(repo, path)
        if cutoff is not None:
            revs = [c for c in revs if datetime.fromisoformat(c.date) < cutoff]
        if revs:
            merged[:0] = [(path, c) for c in revs]
            cutoff = datetime.fromisoformat(revs[0].date)
    return merged


def read_state(repo: Path, state_dir: str | None, doc: str, hist: list[Commit] | None = None,
               taken: frozenset[str] = frozenset(), head: str | None = None) -> dict[str, str]:
    """The record in force at HEAD: the newest name with a state file at HEAD, read from git.

    HEAD is resolved to a commit (or `head` is used) before reading: git reads are
    cached by revision, and the name `HEAD` would outlive a new commit.
    """
    if not state_dir:
        return {}
    head = head or head_sha(repo)
    for name in state_names(doc, hist, taken):
        errors: list[str] = []
        text = show(repo, head, state_dir.rstrip("/") + "/" + name + ".yml", errors.append)
        if not errors:
            return parse_state(text)
    return {}


def state_timeline(repo: Path, state_dir: str | None, doc: str, log=None,
                   hist: list[Commit] | None = None,
                   taken: frozenset[str] = frozenset()) -> list[tuple[str, dict[str, str]]]:
    """(date, fields) for every revision of the document's merged state record, oldest first."""
    if not state_dir:
        return []
    return [(c.date, parse_state(show(repo, c.sha, c.path,
                                      git_failed(log, f"{doc} (state file {path})", c.sha) if log else None)))
            for path, c in state_revisions(repo, state_dir, doc, hist, taken)]


def engine_version_at(revs: list[tuple[str, dict[str, str]]], date: str) -> dict[str, str]:
    """The state record for the sync commit at `date`.

    A sync writes its record in the same commit as the document, an adjacent
    commit seconds later, or its wave's PR — so the first revision at-or-after
    the commit is that sync's record when it lands within two days. Otherwise
    the sync wrote no state and the record last in force applies; a sync before
    the state file existed at all has no record ({} -> "unrecorded").
    """
    when = datetime.fromisoformat(date)
    prior: dict[str, str] = {}
    for d, fields in revs:
        dd = datetime.fromisoformat(d)
        if dd >= when:
            return fields if dd - when <= timedelta(days=2) else prior
        prior = fields
    return prior


def translation_moment(cfg: Config, repo: Path, prose: Prose, f: str, hist: list[Commit],
                       log=sys.stderr, taken: frozenset[str] = frozenset()) -> tuple[str | None, str | None]:
    """The document's translation moment under the configured baseline strategy.

    A `baseline.overrides` entry wins regardless of strategy: it is the reviewed
    correction for a document whose history defeats the rule. One whose prefix
    matches no commit of the history, or several, is ignored, and the strategy decides.
    """
    forced = cfg.baseline.overrides.get(f)
    if forced:
        matched = {c.sha: c.date for c in hist if c.sha.startswith(forced)}
        if len(matched) == 1:
            return next(iter(matched.items()))
        # a prefix that names no commit of the history, or several, names none: the reviewed
        # correction is unreadable, so the configured strategy decides as if it were not there
        if not matched:
            print(f"  {f}: baseline override {forced} matches no commit in its history and is ignored; "
                  f"the {cfg.baseline.strategy} rule decides; correct the prefix", file=log)
        else:
            print(f"  {f}: baseline override {forced} matches {len(matched)} commits "
                  f"({', '.join(m[:12] for m in sorted(matched))}) and is ignored; "
                  f"the {cfg.baseline.strategy} rule decides; lengthen the prefix", file=log)
    if cfg.baseline.strategy == "state-file":
        return _state_file_moment(cfg, repo, f, hist, log, taken)
    for c in hist:  # script-jump
        if prose.is_translated(show(repo, c.sha, c.path, git_failed(log, f, c.sha))):
            return c.sha, c.date
    return None, None


def _state_file_moment(cfg: Config, repo: Path, f: str, hist: list[Commit], log,
                       taken: frozenset[str] = frozenset()) -> tuple[str | None, str | None]:
    st_hist = state_revisions(repo, cfg.machine.state_dir, f, hist, taken)  # type: ignore[arg-type]
    if not st_hist:
        state_path = cfg.machine.state_dir.rstrip("/") + "/" + Path(f).name + ".yml"  # type: ignore[union-attr]
        print(f"  {f}: no state file at {state_path}; untranslated under state-file "
              "(a baseline.overrides entry that matches one commit corrects this)", file=log)
        return None, None
    first = st_hist[0][1]
    for c in hist:
        if c.sha == first.sha:
            return c.sha, c.date
    # the engine sometimes lands a document and its state file as adjacent
    # single-file commits; the document revision the state file describes is
    # then the last one not after the state file's creation
    created = datetime.fromisoformat(first.date)
    prior = [c for c in hist if datetime.fromisoformat(c.date) <= created]
    c = prior[-1] if prior else hist[0]
    return c.sha, c.date


def scan(cfg: Config, out_dir: Path, log=sys.stderr) -> dict:
    repo = cfg.repo
    clear_caches()
    prose = Prose(cfg.prose)
    roster = Roster.load(cfg.resolve(cfg.people.roster))
    ctx = TierContext(cfg, roster, load_overrides(cfg))
    out_dir.mkdir(parents=True, exist_ok=True)
    head = head_sha(repo)
    files = ls_files(repo, cfg.files)
    for doc in sorted(set(cfg.baseline.overrides) - set(files)):
        print(f"  {doc}: baseline override for a document not in `files` ({cfg.files}); ignored",
              file=log)
    taken = frozenset(Path(f).name for f in files)  # current names: their state records are theirs
    print(f"{cfg.name}: {len(files)} documents at {head[:7]}", file=log)

    commit_rows: list[dict] = []
    docs: dict[str, DocResult] = {}
    tier_of: dict[tuple[str, str], str] = {}
    histories: dict[str, list[Commit]] = {}

    # ---- pass 1: history, translation moment, tiers ---------------------------------
    # an override prefix is ambiguous against every commit reachable from HEAD, known before
    # any commit is classified (followed histories leave out merges, which blame can reach);
    # without per-commit overrides there is nothing to judge, so the history is not walked
    if ctx.overrides:
        ctx.know_commits(all_commits(repo))
    for f in files:
        hist = file_history(repo, f)
        histories[f] = hist
        t_sha, t_date = translation_moment(cfg, repo, prose, f, hist, log, taken)
        revs: list[tuple[str, dict[str, str]]] | None = None  # state timeline, read on first sync
        before = True
        for c in hist:
            if c.sha == t_sha:
                before = False
            # trailers are needed for rules 3 and 5 (cached per commit)
            c.trailers = commit_meta(repo, c.sha, ctx.trailer_keys).trailers
            tier = ctx.classify(c, t_sha, before and c.sha != t_sha)
            tier_of[(f, c.sha)] = tier
            row = {"document": f, "sha": c.sha, "author": c.author, "email": c.email,
                   "date": c.date, "subject": c.subject, "tier": tier,
                   "adds": c.adds, "dels": c.dels, "prose_adds": 0, "prose_dels": 0,
                   "prose_chars_added": 0, "prose_chars_deleted": 0,
                   "engine_model": None, "engine_tool_version": None}
            # the engine stamp goes on every sync and on every initial draft that has a
            # state record at its date (same rule); strata count them separately
            if tier in ("ai-sync", "ai-initial"):
                if revs is None:
                    revs = state_timeline(repo, cfg.machine.state_dir, f, log, hist, taken)
                if revs:
                    st = engine_version_at(revs, c.date)
                    if tier == "ai-sync" or st:
                        row["engine_model"] = st.get("model")
                        row["engine_tool_version"] = st.get("tool-version")
            commit_rows.append(row)
        d = DocResult(path=f, translated=t_sha is not None, translation_sha=t_sha,
                      translation_date=t_date, n_commits=len(hist))
        docs[f] = d
        print(f"  {f}: {len(hist)} commits, translated {str(t_date)[:10]}", file=log)

    def tier_for(f: str, sha: str) -> str:
        t = tier_of.get((f, sha))
        if t is None:
            d = docs[f]
            t = ctx.classify_sha(repo, sha, d.translation_sha, d.translation_date)
            tier_of[(f, sha)] = t
        return t

    # ---- pass 2: blame, similarity, churn, pairs, overwrites ----------------------------
    pairs_out: list[dict] = []
    subs: Counter = Counter()
    sub_examples: dict[tuple[str, str], tuple[str, str]] = {}
    overwrites: dict[str, dict] = {}
    delivered_lines = 0   # prose lines the machine delivered: initial translations + sync additions
    rows_by_key = {(r["document"], r["sha"]): r for r in commit_rows}

    for f, d in docs.items():
        if not d.translated:
            continue
        hist = histories[f]
        # composition at HEAD, prose lines only
        comp: Counter = Counter()
        head_text = show(repo, head, f, git_failed(log, f, head))
        d.lines_head = head_text.count("\n")
        for sha, _ln, text in blame_lines(repo, head, f):
            if prose.is_prose(text):
                comp[tier_for(f, sha)] += 1
        d.prose_lines_head = sum(comp.values())
        d.composition = dict(comp)
        tot = d.prose_lines_head or 1
        d.composition_pct = {k: round(100 * v / tot, 1) for k, v in comp.items()}
        d.baseline_survival_pct = d.composition_pct.get("ai-initial", 0.0)
        # similarity initial -> HEAD
        t_path = next((c.path for c in hist if c.sha == d.translation_sha), f)
        init_lines = show(repo, d.translation_sha, t_path,  # type: ignore[arg-type]
                          git_failed(log, f, d.translation_sha)).splitlines()
        delivered_lines += sum(1 for ln in init_lines if prose.is_prose(ln))
        head_lines = head_text.splitlines()
        if init_lines and head_lines:
            d.similarity_initial_head = round(
                difflib.SequenceMatcher(None, init_lines, head_lines).ratio(), 4)
        # commits after the translation moment, by position in the followed history:
        # author dates carry the author's UTC offset, so comparing them as strings
        # misorders commits made in different time zones
        t_idx = next((i for i, c in enumerate(hist) if c.sha == d.translation_sha), None)
        if t_idx is None:   # every translation_moment path picks from hist; guard the invariant
            raise RuntimeError(f"{f}: translation commit {d.translation_sha} not in its followed history")
        post = hist[t_idx + 1:]
        d.commits_by_tier = dict(Counter(tier_of[(f, c.sha)] for c in post))
        # per-commit diffs: prose churn, pairs, overwrites
        churn: Counter = Counter()
        char_churn: Counter = Counter()
        # the document's path at each commit's parent: the path of the preceding commit in
        # the followed history, which differs from the commit's own path when it renamed it
        parent_path = {c.sha: (hist[i - 1].path if i else c.path) for i, c in enumerate(hist)}
        for c in post:
            tier = tier_of[(f, c.sha)]
            old_path = parent_path[c.sha]
            try:
                hunks = parse_hunks(diff_u0(repo, c.sha, c.path, old_path))
            except GitError as e:
                # the commit's churn, pairs and overwrites are missing from the numbers: say so
                git_failed(log, f, c.sha)(str(e))
                continue
            p_adds = sum(1 for h in hunks for ln in h.new if prose.is_prose(ln))
            p_dels = sum(1 for h in hunks for ln in h.old if prose.is_prose(ln))
            churn[tier] += p_adds + p_dels
            # and in characters, so a one-character fix is not credited with the whole line
            paired = [line_pairs(h, prose) for h in hunks]
            pc_adds = pc_dels = 0
            for pairs, adds, dels in paired:
                for _ln, o, n in pairs:
                    if prose.is_prose(o) or prose.is_prose(n):
                        d_chars, a_chars = changed_chars(o, n)
                        pc_dels += d_chars
                        pc_adds += a_chars
                pc_adds += sum(len(x) for x in adds if prose.is_prose(x))
                pc_dels += sum(len(x) for _ln, x in dels if prose.is_prose(x))
            char_churn[tier] += pc_adds + pc_dels
            row = rows_by_key[(f, c.sha)]
            row["prose_adds"], row["prose_dels"] = p_adds, p_dels
            row["prose_chars_added"], row["prose_chars_deleted"] = pc_adds, pc_dels
            if tier == "ai-sync":
                delivered_lines += p_adds
            pr = PR_RE.search(c.subject)
            if tier == "ai-sync":
                # what did the machine replace? blame the deleted prose lines at the parent
                try:
                    parent_blame = {ln: sha for sha, ln, _t in blame_lines(repo, f"{c.sha}^", old_path)}
                except GitError as e:
                    git_failed(log, f, c.sha)(str(e))
                    parent_blame = {}
                prior: Counter = Counter()
                examples: list[dict] = []
                for h in hunks:
                    for i, old in enumerate(h.old):
                        if not prose.is_prose(old):
                            continue
                        osha = parent_blame.get(h.ostart + i)
                        if not osha:
                            continue
                        pt = tier_for(f, osha)
                        prior[pt] += 1
                        if pt in HUMAN_TIERS and len(examples) < 50:
                            examples.append({"line": h.ostart + i, "before": old.strip()[:160],
                                             "after": (h.new[i].strip()[:160] if i < len(h.new) else "")})
                if prior:
                    overwrites.setdefault(c.sha, {"date": c.date, "subject": c.subject, "documents": {}})
                    # each document carries the record its own state file holds for this sync
                    overwrites[c.sha]["documents"][f] = {"prose_deleted_by_prior_tier": dict(prior),
                                                         "examples": examples,
                                                         "engine_model": row["engine_model"],
                                                         "engine_tool_version": row["engine_tool_version"]}
                continue
            if tier == "seed":
                continue
            # fence state of the old side (the line the heading rule tests), read only
            # when an untranslated heading-shaped old line needs it: one cached
            # `git show` of the parent revision, as diffed above
            old_fenced: frozenset[int] | None = None
            for pairs, adds, dels in paired:
                for ln, o, n in pairs:
                    if o.strip() == n.strip():
                        continue
                    in_fence = False
                    if HEADING.match(o) and not prose.is_prose(o):
                        if old_fenced is None:
                            old_fenced = fenced_lines(show(repo, f"{c.sha}^", c.path))
                        in_fence = ln in old_fenced
                    cat, sim = categorise(o, n, prose, in_fence)
                    d_chars, a_chars = changed_chars(o, n)
                    pairs_out.append({"document": f, "sha": c.sha[:8], "date": c.date[:10],
                                      "tier": tier, "pr": pr.group(1) if pr else None,
                                      "category": cat, "taxonomy": CATEGORY_MAP[cat],
                                      "similarity": round(sim, 3), "chars_changed": d_chars + a_chars,
                                      "before": o, "after": n})
                    if tier in HUMAN_TIERS and cat in ("terminology", "punctuation-width", "fluency"):
                        mine_substitutions(o, n, prose, subs, sub_examples)
                # an unpaired line with no target-script content is code, math or
                # markup arriving or leaving, not an omission-taxonomy edit
                for n in adds:
                    if n.strip():
                        cat = "addition" if prose.is_prose(n) else "code-or-markup"
                        pairs_out.append({"document": f, "sha": c.sha[:8], "date": c.date[:10],
                                          "tier": tier, "pr": pr.group(1) if pr else None,
                                          "category": cat, "taxonomy": CATEGORY_MAP[cat],
                                          "similarity": 0.0, "chars_changed": len(n),
                                          "before": "", "after": n})
                for _ln, o in dels:
                    if o.strip():
                        cat = "deletion" if prose.is_prose(o) else "code-or-markup"
                        pairs_out.append({"document": f, "sha": c.sha[:8], "date": c.date[:10],
                                          "tier": tier, "pr": pr.group(1) if pr else None,
                                          "category": cat, "taxonomy": CATEGORY_MAP[cat],
                                          "similarity": 0.0, "chars_changed": len(o),
                                          "before": o, "after": ""})
        d.prose_churn_by_tier = dict(churn)
        d.prose_char_churn_by_tier = dict(char_churn)
        # a human "touch" is a roster-tier commit that changed prose (technical fixes do not count)
        humans = [c for c in post if tier_of[(f, c.sha)] in HUMAN_TIERS
                  and (rows_by_key[(f, c.sha)]["prose_adds"] + rows_by_key[(f, c.sha)]["prose_dels"])
                  >= cfg.review_state.min_prose_lines]
        if humans:
            # first and last by history position (`humans` keeps `post`'s order), like `post` itself;
            # an author date skewed before the translation floors the day count at 0
            d.first_human_touch = humans[0].date
            d.last_human_touch = humans[-1].date
            d.days_to_first_human_touch = max(0, _days(d.translation_date, d.first_human_touch))  # type: ignore[arg-type]
            # roster ids only (author, else the co-author credited); a commit made human
            # by an override with no roster identity adds none — never a display name
            ids = {p.id for p in (ctx.credited_person(c) for c in humans) if p is not None}
            d.human_ids = sorted(ids)
            # syncs after the last human touch in history order (`humans` keeps `post`'s order)
            last_idx = post.index(humans[-1])
            d.syncs_since_last_human_touch = sum(
                1 for c in post[last_idx + 1:] if tier_of[(f, c.sha)] == "ai-sync")
            d.review_state = ("audit-stale"
                              if d.syncs_since_last_human_touch >= cfg.review_state.stale_after_syncs
                              else "human-touched")
        # staleness against the source repository
        src_repo = cfg.resolve(cfg.source.repo)
        if src_repo is not None:
            st = read_state(repo, cfg.machine.state_dir, f, hist, taken, head)
            d.source = {"source_sha": st.get("source-sha"), "model": st.get("model"),
                        "synced_at": st.get("synced-at"), "mode": st.get("mode"),
                        "tool_version": st.get("tool-version"), "pending_commits": None}
            # a missing checkout: git cannot start there, so pending stays unknown (None)
            if st.get("source-sha") and src_repo.is_dir():
                try:
                    pend = log_range(src_repo, f"{st['source-sha']}..HEAD", f)
                    d.source["pending_commits"] = len(pend)
                    d.source["pending_subjects"] = [s for _h, _d, s in pend][:5]
                except GitError as e:
                    git_failed(log, f, st["source-sha"])(str(e))

    for line in ctx.override_report():
        print(f"  {line}", file=log)

    # ---- engine-version strata over the machine's work ----------------------------------
    # keyed by the state-file record each sync wrote; None -> "unrecorded" (pre-engine
    # history, or no state file for the document). Stamped initial drafts are counted
    # in `initial_commits` only; the churn and overwrite totals are re-sync work.
    strata: dict[tuple, dict] = {}
    for r in commit_rows:
        initial = r["tier"] == "ai-initial"
        stamped = r["engine_model"] is not None or r["engine_tool_version"] is not None
        if not (r["tier"] == "ai-sync" or (initial and stamped)):
            continue
        key = (r["engine_model"], r["engine_tool_version"])
        s = strata.setdefault(key, {"model": key[0] or "unrecorded",
                                    "tool_version": key[1] or "unrecorded",
                                    "_shas": set(), "_initial": set(), "_rows": 0, "_first": r["date"],
                                    "prose_churn": 0, "prose_char_churn": 0,
                                    "overwrote_prose_by_prior_tier": Counter()})
        s["_first"] = min(s["_first"], r["date"], key=datetime.fromisoformat)
        if initial:
            s["_initial"].add(r["sha"])
            continue
        s["_shas"].add(r["sha"])
        s["_rows"] += 1
        s["prose_churn"] += r["prose_adds"] + r["prose_dels"]
        s["prose_char_churn"] += r["prose_chars_added"] + r["prose_chars_deleted"]
    for sha, rec in overwrites.items():
        # top-level stamp: the first document's record (kept for compatibility)
        row = rows_by_key[(next(iter(rec["documents"])), sha)]
        rec["engine_model"], rec["engine_tool_version"] = row["engine_model"], row["engine_tool_version"]
        for dd in rec["documents"].values():
            key = (dd["engine_model"], dd["engine_tool_version"])
            if key in strata:
                strata[key]["overwrote_prose_by_prior_tier"].update(dd["prose_deleted_by_prior_tier"])
    engine_strata = [{"model": s["model"], "tool_version": s["tool_version"],
                      "sync_commits": len(s["_shas"]), "sync_document_rows": s["_rows"],
                      "initial_commits": len(s["_initial"]),
                      "prose_churn": s["prose_churn"],
                      "prose_char_churn": s["prose_char_churn"],
                      "overwrote_prose_by_prior_tier": dict(s["overwrote_prose_by_prior_tier"])}
                     for _key, s in sorted(strata.items(),
                                           key=lambda kv: datetime.fromisoformat(kv[1]["_first"]))]

    # ---- write artefacts ----------------------------------------------------------------
    translated = [d for d in docs.values() if d.translated]
    corpus: Counter = Counter()
    churn_total: Counter = Counter()
    char_churn_total: Counter = Counter()
    for d in translated:
        corpus.update(d.composition)
        churn_total.update(d.prose_churn_by_tier)
        char_churn_total.update(d.prose_char_churn_by_tier)
    tot = sum(corpus.values()) or 1
    touched = sum(1 for d in translated if d.first_human_touch is not None)
    days = [d.days_to_first_human_touch for d in translated if d.days_to_first_human_touch is not None]
    src_repo = cfg.resolve(cfg.source.repo)
    source_head = None
    if src_repo is not None:
        if not src_repo.is_dir():   # git cannot even start there; freshness was skipped too
            print(f"source repo {src_repo}: not a directory; source_head is null", file=log)
        else:
            try:
                source_head = head_sha(src_repo)
            except GitError as e:
                print(f"source repo {src_repo}: {e}; source_head is null", file=log)
    run = {
        "textstrata": __version__,
        "config": cfg.name,
        "repo": str(repo),
        "head": head,
        "source_head": source_head,
        "scanned_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "documents": len(files),
        "translated": len(translated),
        "prose_lines": sum(corpus.values()),
        "composition": dict(corpus),
        "composition_pct": {k: round(100 * v / tot, 1) for k, v in corpus.items()},
        "review_state": dict(Counter(d.review_state for d in translated)),
        "pairs": len(pairs_out),
        "pair_categories": dict(Counter(p["category"] for p in pairs_out)),
        "recurring_substitutions": sum(1 for c in subs.values() if c >= 2),
        "engine_strata": engine_strata,
        "tiers": list(TIERS),
        # what the run depended on, so it can be reproduced (content hashes, not timestamps)
        "inputs": {
            "config_sha256": _sha256(cfg.path),
            "roster_sha256": _sha256(cfg.resolve(cfg.people.roster)),
            "overrides_sha256": _sha256(cfg.resolve(cfg.overrides_file)),
            "git_version": git_version(),
        },
        # corpus roll-ups of the per-document flow metrics
        "prose_churn_by_tier": dict(sorted(churn_total.items())),
        "prose_char_churn_by_tier": dict(sorted(char_churn_total.items())),
        "machine_delivered_prose_lines": delivered_lines,
        "human_touched_documents": touched,
        "human_review_coverage_pct": round(100 * touched / len(translated), 1) if translated else None,
        "median_days_to_first_human_touch": float(statistics.median(days)) if days else None,
    }
    (out_dir / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out_dir / "commits.jsonl").open("w", encoding="utf-8") as fh:
        for r in commit_rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out_dir / "documents.json").write_text(
        json.dumps({f: asdict(d) for f, d in docs.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out_dir / "pairs.jsonl").open("w", encoding="utf-8") as fh:
        for p in pairs_out:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    with (out_dir / "substitutions.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["before", "after", "count", "example_before", "example_after"])
        for (a, b), n in subs.most_common():
            if n >= 2:
                ex = sub_examples.get((a, b), ("", ""))
                w.writerow([a, b, n, ex[0], ex[1]])
    (out_dir / "overwrites.json").write_text(json.dumps(overwrites, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    print(f"prose lines {run['prose_lines']}: " + ", ".join(
        f"{k} {v}%" for k, v in sorted(run["composition_pct"].items())), file=log)
    print(f"pairs {run['pairs']}; recurring substitutions {run['recurring_substitutions']}; "
          f"review state {run['review_state']}", file=log)
    return run
