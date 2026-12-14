"""Thin, cacheable wrappers over the git commands the analysis needs.

The commands are porcelain (`git log --follow --numstat`, `git show`,
`git blame --line-porcelain`, `git diff -U0`), and porcelain output depends on
configuration. Every call therefore runs in a pinned environment: user and
system configuration are neutralised (`_env`), and each setting the
repository's own configuration could use to alter these commands' output is
fixed on the command line (`PINNED` plus per-command flags). No network.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

REC, SEP = "\x02", "\x01"


class GitError(RuntimeError):
    pass


# `-c` settings outrank every configuration file, the repository's own included.
# Values are git's defaults, so a repository without configuration scans as before.
PINNED: tuple[str, ...] = (
    "core.quotepath=false",           # non-ASCII paths verbatim in ls-files and numstat
    f"core.attributesFile={os.devnull}",  # no per-user attributes (diff drivers, -diff)
    "core.fsmonitor=false",           # never run a configured hook command
    "core.useReplaceRefs=true",
    "core.bigFileThreshold=512m",     # smaller makes numstat treat documents as binary
    f"diff.orderFile={os.devnull}",   # a missing order file makes every diff fail
    "color.ui=never",
    "diff.algorithm=myers",           # also read by blame in newer git
    "diff.indentHeuristic=true",      # read by diff and blame
    "diff.interHunkContext=0",        # would merge nearby -U0 hunks
    "diff.renames=true",              # `copies` would change --follow and --name-only
    "diff.renameLimit=1000",
    "diff.suppressBlankEmpty=false",
    "diff.noprefix=false",
    "diff.mnemonicPrefix=false",
    "diff.relative=false",
    "log.follow=false",               # true makes a one-path `git log <range>` follow renames
    "log.showRoot=true",              # false drops the root commit's numstat
    "log.showSignature=false",        # true interleaves gpg output with the format
    "i18n.logOutputEncoding=UTF-8",
    "blame.markIgnoredLines=false",
    "blame.markUnblamableLines=false",
)

# Options shared by every command that computes a diff: no colour, no external
# diff or textconv driver, files always treated as text (a `-diff` attribute
# would otherwise turn a document into "Binary files differ"), git's default
# algorithm and rename detection, fixed prefixes.
DIFF_OPTS: tuple[str, ...] = (
    "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--diff-algorithm=myers",
    "--indent-heuristic", "-M", "--src-prefix=a/", "--dst-prefix=b/", "--no-relative",
)
# Commit-display options: no signatures, notes or decorations, UTF-8 output.
LOG_OPTS: tuple[str, ...] = ("--no-show-signature", "--no-notes", "--no-decorate", "--encoding=UTF-8")

_KEEP_ENV = {"GIT_EXEC_PATH"}


def _env() -> dict[str, str]:
    """The process environment with git's own variables removed and user/system config off.

    Dropping every other `GIT_*` variable removes injected configuration
    (`GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`), pathspec modes
    (`GIT_LITERAL_PATHSPECS`, `GIT_ICASE_PATHSPECS`), repository redirection
    (`GIT_DIR`, `GIT_WORK_TREE`), `GIT_EXTERNAL_DIFF` and `GIT_DIFF_OPTS`.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in _KEEP_ENV}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return env


@lru_cache(maxsize=1)
def _safe_directories() -> tuple[str, ...]:
    """The user's and system's `safe.directory` entries, carried over as `-c` settings.

    Neutralising user and system configuration would otherwise also drop this
    ownership gate; it decides only whether git agrees to read a repository,
    never what the commands print. Git itself reads the entries, following
    includes, and empty values (which reset the list) are kept in order, so
    the forwarded settings grant exactly the trust git would.
    """
    out: list[str] = []
    for scope in ("--system", "--global"):
        r = subprocess.run(["git", "config", scope, "--includes", "--null", "--get-all", "safe.directory"],
                           cwd=os.path.abspath(os.sep), capture_output=True, check=False)
        if r.returncode == 0:
            out += r.stdout.decode("utf-8", errors="replace").split("\0")[:-1]
    return tuple(out)


def _trust() -> list[str]:
    """`-c safe.directory=...` arguments, given to every git call so all see the repository alike."""
    return [a for d in _safe_directories() for a in ("-c", f"safe.directory={d}")]


@lru_cache(maxsize=64)
def _driver_pins(repo: str) -> tuple[str, ...]:
    """`diff.<driver>.binary=false` for every diff driver the repository configures.

    `--text` makes `-U0` diffs ignore a driver's `binary` setting, but numstat
    still honours it and would report `-` for a document. (A `-diff` or
    `binary` attribute in `.git/info/attributes` is not configuration and is
    not neutralised here; it affects numstat's `adds`/`dels` only.)
    """
    r = subprocess.run(["git", *_trust(), "config", "--name-only", "--get-regexp", r"^diff\..+\.binary$"],
                       cwd=repo, env=_env(), capture_output=True, check=False)
    keys = r.stdout.decode("utf-8", errors="replace").split("\n") if r.returncode == 0 else []
    return tuple(sorted({f"{k}=false" for k in keys if k}))


def run(repo: Path, *args: str) -> str:
    cmd = ["git", "--no-pager", *_trust()]
    for kv in (*PINNED, *_driver_pins(str(repo))):
        cmd += ["-c", kv]
    r = subprocess.run([*cmd, *args], cwd=repo, env=_env(), capture_output=True, check=False)
    if r.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace')[:400]}")
    return r.stdout.decode("utf-8", errors="replace")


def iso_date(d: str) -> str:
    """Normalise a git `%aI` date: newer git writes a UTC offset as `Z`, older as `+00:00`.

    Artefacts use `+00:00` throughout, so the output does not depend on git's version.
    """
    return d[:-1] + "+00:00" if d.endswith("Z") else d


@dataclass
class Commit:
    sha: str
    author: str
    email: str
    date: str           # ISO 8601, author date
    subject: str
    adds: int = 0       # numstat for the followed path
    dels: int = 0
    path: str = ""      # path as of this commit (renames followed)
    body: str = ""      # lazily filled
    trailers: dict[str, list[str]] = field(default_factory=dict)

    @property
    def sha7(self) -> str:
        return self.sha[:7]


def head_sha(repo: Path) -> str:
    return run(repo, "rev-parse", "HEAD").strip()


def git_version() -> str:
    """`git --version`, recorded in run.json: blame and rename detection vary by version."""
    r = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False)
    return r.stdout.strip()


def all_commits(repo: Path) -> list[str]:
    """Every commit reachable from HEAD, merges included."""
    return [s for s in run(repo, "rev-list", "HEAD").split("\n") if s]


def ls_files(repo: Path, glob: str) -> list[str]:
    return [p for p in run(repo, "ls-files", "-z", "--", glob).split("\0") if p]


def file_history(repo: Path, path: str) -> list[Commit]:
    """Oldest-first commits touching `path`, following renames, with per-file numstat.

    `--topo-order` lists no parent after its child, whatever the committer clocks say,
    so position in this list is ancestry order.
    """
    out = run(repo, "log", "--follow", "--topo-order", *LOG_OPTS, *DIFF_OPTS, "--diff-merges=off",
              f"--format={REC}%H{SEP}%an{SEP}%ae{SEP}%aI{SEP}%s", "--numstat", "--", path)
    commits: list[Commit] = []
    cur: Commit | None = None
    for line in out.splitlines():
        if line.startswith(REC):
            sha, an, ae, date, subject = line[1:].split(SEP, 4)
            date = iso_date(date)
            cur = Commit(sha=sha, author=an, email=ae, date=date, subject=subject, path=path)
            commits.append(cur)
        elif line.strip() and cur is not None:
            m = re.match(r"^(\d+|-)\t(\d+|-)\t(.*)$", line)
            if m:
                a, d, p = m.groups()
                cur.adds = 0 if a == "-" else int(a)
                cur.dels = 0 if d == "-" else int(d)
                if "=>" in p:
                    m2 = re.match(r"^(.*)\{(.*) => (.*)\}(.*)$", p)
                    cur.path = ((m2.group(1) + m2.group(3) + m2.group(4)).replace("//", "/")
                                if m2 else p.split(" => ")[-1].strip())
                else:
                    cur.path = p
    commits.reverse()
    return commits


@lru_cache(maxsize=4096)
def _show_cached(repo: str, sha: str, path: str) -> tuple[str, str | None]:
    try:
        return run(Path(repo), "show", "--no-textconv", f"{sha}:{path}"), None
    except GitError as e:
        return "", str(e)


def show(repo: Path, sha: str, path: str, on_error=None) -> str:
    """`path` at `sha`; "" when git fails, after passing the error to `on_error` if given."""
    text, err = _show_cached(str(repo), sha, path)
    if err is not None and on_error is not None:
        on_error(err)
    return text


@lru_cache(maxsize=8192)
def _meta_cached(repo: str, sha: str, trailer_keys: tuple[str, ...]) -> tuple[str, str, str, str, str, str]:
    # git's own trailer parsing: only the message's final trailer block, continuation
    # lines unfolded, with `:` as the only separator whatever the configuration says.
    # Declaring the keys we read as configured trailers makes git accept a final
    # paragraph that mixes them with free text (it needs >=25% trailer lines then).
    cfg: list[str] = ["-c", "trailer.separators=:"]
    for key in trailer_keys:
        cfg += ["-c", f"trailer.{key.lower()}.key={key}"]
    out = run(Path(repo), *cfg, "show", "-s", *LOG_OPTS,
              f"--format=%an{SEP}%ae{SEP}%aI{SEP}%s{SEP}%(trailers:only,unfold){SEP}%b", sha)
    an, ae, date, subject, trailers, body = out.split(SEP, 5)
    return an, ae, iso_date(date), subject, trailers, body


# horizontal whitespace only: `\s` would carry an empty value across the newline into the next trailer
TRAILER = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*):[ \t]*(.*?)[ \t]*$", re.MULTILINE)


def commit_meta(repo: Path, sha: str, trailer_keys: tuple[str, ...] = ("Co-authored-by",)) -> Commit:
    """Author, date, subject, body and trailers (from git's trailer block) for any commit (cached).

    `trailer_keys` are declared to git as configured trailers (see `_meta_cached`).
    """
    an, ae, date, subject, trailers, body = _meta_cached(str(repo), sha, tuple(trailer_keys))
    c = Commit(sha=sha, author=an, email=ae, date=date, subject=subject, body=body)
    c.trailers = parse_trailers(trailers)
    return c


def parse_trailers(block: str) -> dict[str, list[str]]:
    """`{key (lower case): [values]}` from git's `%(trailers:only,unfold)` output.

    The input is the trailer block git has already separated from the body;
    this only splits its `Key: value` lines.
    """
    out: dict[str, list[str]] = {}
    for key, val in TRAILER.findall(block or ""):
        out.setdefault(key.lower(), []).append(val)
    return out


@lru_cache(maxsize=8192)
def changed_paths(repo: Path | str, sha: str) -> tuple[str, ...]:
    out = run(Path(repo), "show", *LOG_OPTS, *DIFF_OPTS, "--cc", "--name-only", "--format=", sha)
    return tuple(p for p in out.split("\n") if p)


def clear_caches() -> None:
    """Forget cached git output, so a new scan sees the repository's configuration afresh."""
    for f in (_safe_directories, _driver_pins, _show_cached, _meta_cached, changed_paths):
        f.cache_clear()


BLAME_HDR = re.compile(r"^([0-9a-f]{40}) (\d+) (\d+)")


def blame_lines(repo: Path, rev: str, path: str) -> list[tuple[str, int, str]]:
    """[(sha, final_line_no, text)] for `path` at `rev`, whitespace- and move-insensitive."""
    out = run(repo, "blame", "-w", "-M", "--no-textconv", "--ignore-revs-file=",
              "--line-porcelain", rev, "--", path)
    rows: list[tuple[str, int, str]] = []
    cur_sha, cur_ln = None, 0
    for line in out.splitlines():
        m = BLAME_HDR.match(line)
        if m:
            cur_sha, cur_ln = m.group(1), int(m.group(3))
        elif line.startswith("\t") and cur_sha:
            rows.append((cur_sha, cur_ln, line[1:]))
    return rows


def diff_u0(repo: Path, sha: str, path: str, old_path: str | None = None) -> str:
    """`path` changed by `sha`, against `old_path` at the parent when the commit renamed it."""
    if old_path and old_path != path:
        return run(repo, "diff", *DIFF_OPTS, "-U0", "--inter-hunk-context=0",
                   f"{sha}^:{old_path}", f"{sha}:{path}")
    return run(repo, "diff", *DIFF_OPTS, "-U0", "--inter-hunk-context=0", f"{sha}^", sha, "--", path)


def log_range(repo: Path, rng: str, path: str) -> list[tuple[str, str, str]]:
    out = run(repo, "log", "--no-follow", *LOG_OPTS, f"--format=%H{SEP}%aI{SEP}%s", rng, "--", path)
    rows = [ln.split(SEP, 2) for ln in out.splitlines() if ln.strip()]
    return [(h, iso_date(d), s) for h, d, s in rows]
