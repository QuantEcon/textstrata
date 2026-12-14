"""Change categories — *what* kind of change — from before/after line pairs.

A commit's `-U0` diff is split into hunks, old and new lines are paired within
each hunk by similarity, and every pair is categorised by a deterministic
string rule. The rule's buckets map onto the flywheel taxonomy (terminology /
accuracy / fluency / style / formatting / omission) via CATEGORY_MAP; accuracy
cannot be separated from fluency by a string rule and is left to adjudication.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass

from .prose import Prose

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# A markdown heading of level 2+ (at most three leading spaces, as in CommonMark) is
# prose structure, not code — unless the line sits inside a fenced code block, where
# it is a comment (see `fenced_lines`). A level-1 `# ` line is indistinguishable from
# a code comment by the line alone and is left to `prose.code_patterns`; so is an
# indented `## ` comment.
HEADING = re.compile(r"^ {0,3}#{2,6}\s")
# A CommonMark code fence: up to three spaces, then three or more backticks or tildes.
# A backtick fence's info string may not contain a backtick.
FENCE = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})")
# An opener may also follow a single list marker on the same line (`- ```python`,
# `1. ~~~`); the block then belongs to the list item, at the item's content indent.
FENCE_OPEN = re.compile(r"^ {0,3}((?:[-*+]|\d{1,9}[.)]) {1,4})?(`{3,}(?=[^`]*$)|~{3,})")
# A list item's marker line, for the content indent of a fence opened on its own line
# inside the item (`- step` then `  ```python`).
LIST_ITEM = re.compile(r"^( *)(?:[-*+]|\d{1,9}[.)])( {1,4}|$)")
# Inline links and images: their brackets (and any `=` in the URL) are not code. A `[`
# right after an identifier character (any script), `]` or `)` is indexing (`results[k](t)`,
# `α[k](t)`), not a link. The destination may hold escaped parentheses and one level of
# balanced ones (`Guide_(v2)`).
MD_LINK = re.compile(r"(?<![\w\])])!?\[[^\]\n]*\]\((?:[^()\\\n]|\\.|\([^()\n]*\))*\)")
# A quoted string in code position (after `(`, `=`, `[`, `{`): link-shaped text inside it is
# string content (`print('[a](b)')`), not a markdown link, and is left for the code patterns.
CODE_STRING = re.compile(r"""[(=\[{]\s*[rbfuRBFU]{0,2}(['"])(?:\\.|(?!\1)[^\\\n])*\1""")
# A link is masked, not deleted, so a word after a leading link (`[Download](u) from ...`)
# does not become the start of the line for anchored patterns.
LINK_MASK = "\ufffc"
PUNCT_ONLY = re.compile(r"[\d\s.,，。%$()（）:：;；*#\-—>]*")

CATEGORIES = ("terminology", "fluency", "retranslation", "addition", "deletion",
              "punctuation-width", "code-or-markup", "localise-code-label")

# mechanical bucket -> flywheel taxonomy
CATEGORY_MAP = {
    "terminology": "terminology",
    "fluency": "fluency",            # accuracy is a subset, split only by adjudication
    "retranslation": "fluency",
    "addition": "omission",
    "deletion": "omission",
    "punctuation-width": "style",
    "code-or-markup": "formatting",
    "localise-code-label": "formatting",
}

SHORT = 14   # max chars for a replacement to count as a word-choice edit


@dataclass
class Hunk:
    ostart: int
    nstart: int
    old: list[str]
    new: list[str]


def parse_hunks(diff_text: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    cur: Hunk | None = None
    for line in diff_text.splitlines():
        m = HUNK.match(line)
        if m:
            cur = Hunk(int(m.group(1)), int(m.group(3)), [], [])
            hunks.append(cur)
        elif cur is not None and line.startswith("-") and not line.startswith("---"):
            cur.old.append(line[1:])
        elif cur is not None and line.startswith("+") and not line.startswith("+++"):
            cur.new.append(line[1:])
    return hunks


def fenced_lines(text: str) -> frozenset[int]:
    """1-based numbers of the lines inside fenced code blocks (delimiters excluded).

    Lines are counted as git counts them, on `\\n` only (a trailing `\\r` is ignored), and
    tabs are expanded to four-column stops before indentation is measured. CommonMark
    fences: an opener of three or more backticks or tildes, with up to three leading
    spaces, is closed by a fence of the same character, at least as long, with nothing
    after it but whitespace; an unclosed fence runs to the end of the text. A fence in a
    list item, opened directly after its marker (`- ```python`) or on its own line at the
    item's content indent plus up to three spaces, belongs to that item: its closer sits
    at the content indent (plus up to three spaces), and a non-blank line indented less
    than that ends the item and the block. An item is taken to end at the first non-blank
    line, outside a fence, indented less than its content (a lazy continuation line ends
    it too early, and a later fence is then read at the top level). Fences in block quotes
    and indented code blocks are not recognised.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()       # the newline ending the last line starts no new line
    inside: list[int] = []
    opener, base = "", 0   # open fence's run of backticks or tildes; its content indent
    items: list[int] = []  # content indents of the open list items, innermost last
    for i, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r").expandtabs(4)
        indent = len(line) - len(line.lstrip(" "))
        if opener and base and line.strip() and indent < base:
            opener, base = "", 0   # the list item ended, and its fence with it
        if not opener:
            if not line.strip():
                continue
            while items and indent < items[-1]:
                items.pop()
            cand = items[-1] if items else 0
            m = FENCE_OPEN.match(line[cand:])
            if m:
                opener = m.group(2)
                base = cand + m.start(2) if m.group(1) else cand
                if m.group(1):
                    items.append(base)
                continue
            li = LIST_ITEM.match(line[cand:])
            if li and len(li.group(1)) <= 3:
                items.append(cand + li.end() if li.group(2) else cand + li.end() + 1)
            continue
        m = FENCE.match(line[base:])
        if (m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener)
                and not line[base + m.end():].strip()):
            opener, base = "", 0
            continue
        inside.append(i)
    return frozenset(inside)


def is_codeish(line: str, prose: Prose, in_fence: bool = False) -> bool:
    """Whether an untranslated line looks like code or markup whose label could be localised.

    The code patterns come from config (`prose.code_patterns`); with none, no line is. A heading-shaped line is
    exempt — it is prose structure — unless `in_fence` says it sits inside a fenced code
    block, where the patterns decide as for any other line.
    """
    if HEADING.match(line) and not in_fence:
        return False
    masked = mask_links(line)
    return any(p.search(masked) for p in prose.code)


def mask_links(line: str) -> str:
    """Replace inline links and images with LINK_MASK, except inside a quoted string in code."""
    strings = [m.span() for m in CODE_STRING.finditer(line)]

    def mask(m: re.Match) -> str:
        inside = any(a <= m.start() < b for a, b in strings)
        return m.group(0) if inside else LINK_MASK
    return MD_LINK.sub(mask, line)


def categorise(old: str, new: str, prose: Prose, in_fence: bool = False) -> tuple[str, float]:
    """Category and similarity of one before/after pair.

    `in_fence`: the old line sits inside a fenced code block in its file revision
    (default: not known, treated as outside), which lifts the heading exemption.
    """
    o_p, n_p = prose.is_prose(old), prose.is_prose(new)
    sm = difflib.SequenceMatcher(None, old, new)
    sim = sm.ratio()
    if not o_p and n_p and is_codeish(old, prose, in_fence):
        return "localise-code-label", sim
    if not o_p and not n_p:
        return "code-or-markup", sim
    if prose.normalise(old) == prose.normalise(new):
        return "punctuation-width", sim
    ops = sm.get_opcodes()
    reps = [(old[i1:i2], new[j1:j2]) for t, i1, i2, j1, j2 in ops if t == "replace"]
    ins = [new[j1:j2] for t, i1, i2, j1, j2 in ops if t == "insert"]
    dels = [old[i1:i2] for t, i1, i2, j1, j2 in ops if t == "delete"]
    if (sim >= 0.6 and reps
            and all(len(a) <= SHORT and len(b) <= SHORT for a, b in reps)
            and all(len(x) <= SHORT for x in ins) and all(len(x) <= SHORT for x in dels)):
        return "terminology", sim
    if sim >= 0.35:
        return "fluency", sim
    return "retranslation", sim


def changed_chars(old: str, new: str) -> tuple[int, int]:
    """(deleted, added) character counts between paired lines, from SequenceMatcher opcodes."""
    dels = adds = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new).get_opcodes():
        if tag in ("replace", "delete"):
            dels += i2 - i1
        if tag in ("replace", "insert"):
            adds += j2 - j1
    return dels, adds


def line_pairs(h: Hunk, prose: Prose) -> tuple[list[tuple[int, str, str]], list[str], list[tuple[int, str]]]:
    """Pair old/new lines within a hunk. Returns (pairs[(old_lineno, old, new)], adds, dels[(old_lineno, old)])."""
    old, new = h.old, h.new
    if not old:
        return [], list(new), []
    if not new:
        return [], [], [(h.ostart + i, o) for i, o in enumerate(old)]
    sm = difflib.SequenceMatcher(None, [prose.normalise(x)[:60] for x in old],
                                 [prose.normalise(x)[:60] for x in new])
    pairs: list[tuple[int, str, str]] = []
    adds: list[str] = []
    dels: list[tuple[int, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "equal"):
            o_blk, n_blk = old[i1:i2], new[j1:j2]
            for k in range(max(len(o_blk), len(n_blk))):
                o = o_blk[k] if k < len(o_blk) else None
                n = n_blk[k] if k < len(n_blk) else None
                if o is not None and n is not None:
                    pairs.append((h.ostart + i1 + k, o, n))
                elif n is not None:
                    adds.append(n)
                elif o is not None:
                    dels.append((h.ostart + i1 + k, o))
        elif tag == "insert":
            adds.extend(new[j1:j2])
        elif tag == "delete":
            dels.extend((h.ostart + i, old[i]) for i in range(i1, i2))
    return pairs, adds, dels


def mine_substitutions(old: str, new: str, prose: Prose, counter: Counter,
                       examples: dict[tuple[str, str], tuple[str, str]]) -> None:
    """Short (before, after) replacements inside a pair — glossary candidates when they recur."""
    sm = difflib.SequenceMatcher(None, old, new)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        a, b = old[i1:i2].strip(), new[j1:j2].strip()
        if not (0 < len(a) <= SHORT and 0 < len(b) <= SHORT):
            continue
        if not (prose.is_prose(a) or prose.is_prose(b)):
            continue
        if PUNCT_ONLY.fullmatch(a):
            continue
        counter[(a, b)] += 1
        examples.setdefault((a, b), (old.strip()[:120], new.strip()[:120]))
