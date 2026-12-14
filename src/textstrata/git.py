"""Thin, cacheable wrappers over the git commands the analysis needs.

Everything is plumbing-level and deterministic: `git log --follow --numstat`,
`git show`, `git blame --line-porcelain`, `git diff -U0`. No network.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

REC, SEP = "\x02", "\x01"


class GitError(RuntimeError):
    pass


def run(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, check=False)
    if r.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace')[:400]}")
    return r.stdout.decode("utf-8", errors="replace")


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


def ls_files(repo: Path, glob: str) -> list[str]:
    return [p for p in run(repo, "ls-files", "--", glob).split("\n") if p]


def file_history(repo: Path, path: str) -> list[Commit]:
    """Oldest-first commits touching `path`, following renames, with per-file numstat."""
    out = run(repo, "log", "--follow", f"--format={REC}%H{SEP}%an{SEP}%ae{SEP}%aI{SEP}%s",
              "--numstat", "--", path)
    commits: list[Commit] = []
    cur: Commit | None = None
    for line in out.splitlines():
        if line.startswith(REC):
            sha, an, ae, date, subject = line[1:].split(SEP, 4)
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
def _show_cached(repo: str, sha: str, path: str) -> str:
    try:
        return run(Path(repo), "show", f"{sha}:{path}")
    except GitError:
        return ""


def show(repo: Path, sha: str, path: str) -> str:
    return _show_cached(str(repo), sha, path)


@lru_cache(maxsize=8192)
def _meta_cached(repo: str, sha: str, trailer_keys: tuple[str, ...]) -> tuple[str, str, str, str, str, str]:
    # git's own trailer parsing: only the message's final trailer block, continuation
    # lines unfolded, with `:` as the only separator whatever the configuration says.
    # Declaring the keys we read as configured trailers makes git accept a final
    # paragraph that mixes them with free text (it needs >=25% trailer lines then).
    cfg: list[str] = ["-c", "trailer.separators=:"]
    for key in trailer_keys:
        cfg += ["-c", f"trailer.{key.lower()}.key={key}"]
    out = run(Path(repo), *cfg, "show", "-s",
              f"--format=%an{SEP}%ae{SEP}%aI{SEP}%s{SEP}%(trailers:only,unfold){SEP}%b", sha)
    an, ae, date, subject, trailers, body = out.split(SEP, 5)
    return an, ae, date, subject, trailers, body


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
    out = run(Path(repo), "show", "--name-only", "--format=", sha)
    return tuple(p for p in out.split("\n") if p)


BLAME_HDR = re.compile(r"^([0-9a-f]{40}) (\d+) (\d+)")


def blame_lines(repo: Path, rev: str, path: str) -> list[tuple[str, int, str]]:
    """[(sha, final_line_no, text)] for `path` at `rev`, whitespace- and move-insensitive."""
    out = run(repo, "blame", "-w", "-M", "--line-porcelain", rev, "--", path)
    rows: list[tuple[str, int, str]] = []
    cur_sha, cur_ln = None, 0
    for line in out.splitlines():
        m = BLAME_HDR.match(line)
        if m:
            cur_sha, cur_ln = m.group(1), int(m.group(3))
        elif line.startswith("\t") and cur_sha:
            rows.append((cur_sha, cur_ln, line[1:]))
    return rows


def diff_u0(repo: Path, sha: str, path: str) -> str:
    return run(repo, "diff", "-U0", f"{sha}^", sha, "--", path)


def log_range(repo: Path, rng: str, path: str) -> list[tuple[str, str, str]]:
    out = run(repo, "log", f"--format=%H{SEP}%aI{SEP}%s", rng, "--", path)
    return [tuple(ln.split(SEP, 2)) for ln in out.splitlines() if ln.strip()]  # type: ignore[misc]
