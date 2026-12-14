"""Provenance tiers — *who* made a change — assigned per commit by precedence.

    1. the document's translation moment, whatever its author
       or subject (a sync-signed or bot-authored first draft
       included)                                                -> ai-initial
    2. bot author (other than a declared AI agent), or the
       machine's sync signature                                 -> ai-sync
       (per-commit overrides are applied next: they may not reclassify
        baseline or machine commits)
    3. disclosed AI assistance: trailer, AI co-author, or an
       AI-agent author                                          -> ai-assisted
    4. author resolves to roster role `editor`                  -> human-editor
    5. author resolves to roster role `translator`              -> human-translator
       (a roster member named in a Co-authored-by trailer on an otherwise
        non-roster commit is credited — the transcription path)
    6. commit precedes the translation moment                   -> seed
    7. anything else, the maintainer included                   -> ai-assisted (default-deny)

Content rules (1–2) outrank author rules (3–7): the translation moment is AI
regardless of who committed it, and it is the initial draft even when the
engine committed it with its sync signature.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .config import Config
from .git import Commit, changed_paths, commit_meta
from .roster import Person, Roster, trailer_address

HUMAN_TIERS = ("human-editor", "human-translator")


@dataclass
class TierContext:
    cfg: Config
    roster: Roster
    overrides: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        m = self.cfg.machine
        self._bots = [re.compile(p, re.IGNORECASE) for p in m.bots]
        self._sync = [re.compile(p, re.IGNORECASE) for p in m.sync]
        self._agents = [re.compile(p, re.IGNORECASE) for p in self.cfg.disclosure.authors]
        self._trailers = {t.lower() for t in self.cfg.disclosure.trailers}
        self._coauthors = [re.compile(p, re.IGNORECASE) for p in self.cfg.disclosure.coauthors]
        self._negatives = {v.strip().lower() for v in self.cfg.disclosure.negatives}
        # trailers the rules read, declared to git so mixed final paragraphs still parse
        self.trailer_keys = tuple(dict.fromkeys([*self.cfg.disclosure.trailers, "Co-authored-by"]))
        self._roles = dict(self.cfg.people.roles)
        self._known: set[str] = set()                   # every commit reachable from HEAD
        self._seen: set[str] = set()                    # every commit classified
        self._shadowed: dict[str, set[str]] = {}        # override -> {sha, tier} rules 1-2 kept
        self._applied: set[str] = set()                 # overrides that decided a tier

    # --- rule 2 (rule 1, the translation moment, is checked in classify) ------------
    def is_bot(self, c: Commit) -> bool:
        # declared AI agents (rule 3) are not "the machine": their commits are AI-assisted, not sync
        if self.is_agent(c):
            return False
        return any(p.search(c.author) or p.search(c.email) for p in self._bots)

    def is_sync(self, c: Commit) -> bool:
        if not any(p.search(c.subject) for p in self._sync):
            return False
        m = self.cfg.machine
        if m.state_dir and m.require_state_change:
            prefix = m.state_dir.rstrip("/") + "/"
            return any(p.startswith(prefix) for p in changed_paths(str(self.cfg.repo), c.sha))
        return True

    # --- rule 3 -----------------------------------------------------------------
    def is_agent(self, c: Commit) -> bool:
        return any(p.search(c.author) or p.search(c.email) for p in self._agents)

    def is_ai_coauthor(self, value: str) -> bool:
        """A `Co-authored-by:` value whose e-mail (or bare handle) matches disclosure.coauthors."""
        _kind, addr = trailer_address(value)
        return bool(addr) and any(p.search(addr) for p in self._coauthors)

    def discloses_ai(self, c: Commit) -> bool:
        # a disclosure trailer counts unless its value is a declared negative ("none")
        for key, vals in c.trailers.items():
            if key in self._trailers and any(v.strip().lower() not in self._negatives for v in vals):
                return True
        return any(self.is_ai_coauthor(v) for v in c.trailers.get("co-authored-by", []))

    # --- rules 4–5 --------------------------------------------------------------
    def credited_person(self, c: Commit) -> Person | None:
        """The roster member a commit is credited to: its author, else a roster co-author."""
        person = self.roster.resolve_email(c.email)
        if person is None:
            for val in c.trailers.get("co-authored-by", []):
                person = self.roster.resolve_trailer(val)
                if person is not None:
                    break
        return person

    def role_tier(self, c: Commit) -> str | None:
        person = self.credited_person(c)
        if person is None:
            return None
        return self._roles.get(person.role)

    def override_for(self, c: Commit) -> str | None:
        for prefix, tier in self.overrides.items():
            if c.sha.startswith(prefix):
                # a prefix that names more than one commit names none: applying it
                # would correct a commit nobody reviewed
                if any(s != c.sha and s.startswith(prefix) for s in self._known):
                    return None
                self._applied.add(prefix)
                return tier
        return None

    def know_commits(self, shas) -> None:
        """Tell the context every commit reachable from HEAD, before classifying.

        Ambiguity of an override prefix is judged against these alone, so the
        answer does not depend on which commits are classified, or in what order.
        """
        self._known.update(shas)

    def override_report(self) -> list[str]:
        """Scan-log lines for per-commit overrides that cannot apply as written.

        An override is reported when it matches no classified commit, more than
        one commit reachable from HEAD (it is then ignored), or only commits that
        rules 1–2 keep.
        """
        lines = []
        for prefix in sorted(self.overrides):
            matched = sorted(s for s in self._known if s.startswith(prefix))
            if len(matched) > 1:
                lines.append(f"override {prefix} matches {len(matched)} commits "
                             f"({', '.join(m[:12] for m in matched)}) and is ignored; lengthen the prefix")
            elif not any(s.startswith(prefix) for s in self._seen):
                lines.append(f"override {prefix} matches no commit in the scanned histories")
            elif prefix in self._shadowed and prefix not in self._applied:
                lines.append(f"override {prefix} not applied: {', '.join(sorted(self._shadowed[prefix]))} "
                             "(machine and baseline rules cannot be overridden)")
        return lines

    def _note_shadowed(self, c: Commit, tier: str) -> None:
        for prefix in self.overrides:
            if c.sha.startswith(prefix):
                self._shadowed.setdefault(prefix, set()).add(f"{c.sha[:12]} is {tier}")

    def is_machine(self, c: Commit) -> bool:
        """Bot author or sync signature (rule 2's test, independent of the translation moment)."""
        return self.is_bot(c) or self.is_sync(c)

    def classify(self, c: Commit, translation_sha: str | None, before_translation: bool) -> str:
        self._seen.add(c.sha)
        if translation_sha and c.sha == translation_sha:
            self._note_shadowed(c, "ai-initial")
            return "ai-initial"
        if self.is_machine(c):
            self._note_shadowed(c, "ai-sync")
            return "ai-sync"
        ov = self.override_for(c)
        if ov is not None:
            return ov
        if self.is_agent(c) or self.discloses_ai(c):
            return "ai-assisted"
        tier = self.role_tier(c)
        if tier is not None:
            return tier
        if before_translation:
            return "seed"
        return "ai-assisted"

    def classify_sha(self, repo: Path, sha: str, translation_sha: str | None,
                     translation_date: str | None) -> str:
        """Classify a commit that is not in the document's followed history (e.g. a merge).

        With no history position to go by, it is placed by parsed author date; the
        ISO strings carry differing UTC offsets and do not compare as text.
        """
        c = commit_meta(repo, sha, self.trailer_keys)
        before = bool(translation_date
                      and datetime.fromisoformat(c.date) < datetime.fromisoformat(translation_date))
        return self.classify(c, translation_sha, before)
