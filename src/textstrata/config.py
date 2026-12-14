"""Configuration: one YAML file per target repository.

Everything repository- or program-specific lives here — which script marks
translated prose, how machine commits are recognised, where the people roster
is, which tiers the roster roles map to — so the analysis modules stay generic.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# Unicode ranges per script. `re` has no \p{Script=...}, so ranges are spelled out.
SCRIPTS: dict[str, str] = {
    "Han": "㐀-䶿一-鿿豈-﫿",
    "Arabic": "؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿",
    "Malayalam": "ഀ-ൿ",
    "Devanagari": "ऀ-ॿ",
    "Cyrillic": "Ѐ-ӿ",
    "Greek": "Ͱ-Ͽ",
    "Hangul": "가-힯ᄀ-ᇿ",
    "Hiragana": "぀-ゟ",
    "Katakana": "゠-ヿ",
}

TIERS = ("ai-sync", "ai-initial", "ai-assisted", "human-editor", "human-translator", "seed")

# Full-width punctuation normalisation used to detect width-only edits (Han scripts).
HAN_PUNCT_MAP: dict[str, str] = {
    ",": "，", ".": "。", "(": "（", ")": "）", ":": "：", ";": "；", "?": "？", "!": "！",
    '"': "", "“": "", "”": "", "'": "", "‘": "", "’": "", "、": "，", "《": "", "》": "",
}


class ConfigError(ValueError):
    pass


SHA_PREFIX = re.compile(r"[0-9a-f]{7,40}")


def sha_prefix(value: Any, where: str) -> str:
    """Validate a commit SHA prefix from YAML: a string of 7 to 40 hex digits.

    An unquoted all-digit SHA reaches us as a number (`0123456` is read as the
    octal 42798), and would silently never match, so it is an error.
    """
    if isinstance(value, (int, float)):
        raise ConfigError(f"{where}: SHA {value!r} was read by YAML as a number; quote it "
                          "(for example '0123456')")
    if not isinstance(value, str):
        raise ConfigError(f"{where}: SHA must be a string of hex digits, got {value!r}")
    v = value.strip().lower()
    if not SHA_PREFIX.fullmatch(v):
        raise ConfigError(f"{where}: {value!r} is not a SHA prefix of 7 to 40 hex digits")
    return v


@dataclass
class ProseConfig:
    strategy: str = "script"            # script | source-diff (planned)
    script: str | None = "Han"
    script_regex: str | None = None     # overrides `script`
    threshold: float = 0.05             # ratio that marks the translation moment
    punctuation_map: dict[str, str] = field(default_factory=dict)
    # regexes (searched) marking an untranslated line as code whose label may be localised;
    # empty by default: the tool assumes nothing about a project's markup or language
    code_patterns: list[str] = field(default_factory=list)

    def pattern(self) -> re.Pattern[str]:
        if self.script_regex:
            return re.compile(self.script_regex)
        if self.script not in SCRIPTS:
            raise ConfigError(f"unknown script {self.script!r}; known: {sorted(SCRIPTS)}")
        return re.compile(f"[{SCRIPTS[self.script]}]")


@dataclass
class BaselineConfig:
    strategy: str = "script-jump"       # script-jump | state-file
    overrides: dict[str, str] = field(default_factory=dict)   # file -> sha prefix


@dataclass
class MachineConfig:
    bots: list[str] = field(default_factory=lambda: [r"\[bot\]", r"dependabot", r"github-actions"])
    sync: list[str] = field(default_factory=list)             # subject regexes
    state_dir: str | None = None                              # e.g. .translate/state
    require_state_change: bool = False                        # sync must also touch state_dir


@dataclass
class DisclosureConfig:
    trailers: list[str] = field(default_factory=lambda: ["AI-Assisted"])
    authors: list[str] = field(default_factory=lambda: [r"copilot-swe-agent"])   # AI agents
    coauthors: list[str] = field(default_factory=list)   # regexes on a Co-authored-by address
    negatives: list[str] = field(default_factory=lambda: ["none"])   # trailer values that disclose nothing


@dataclass
class PeopleConfig:
    roster: str | None = None
    roles: dict[str, str] = field(default_factory=lambda: {
        "editor": "human-editor", "translator": "human-translator"})


@dataclass
class PrChannelConfig:
    repo: str | None = None             # owner/name slug (the checkout's remote may be a fork)
    since: str | None = None            # ISO date; earlier review comments are skipped


@dataclass
class ReviewStateConfig:
    stale_after_syncs: int = 3          # ai-sync commits since last human touch -> audit-stale
    min_prose_lines: int = 1            # prose lines a roster commit must change to count as a touch


@dataclass
class SourceConfig:
    repo: str | None = None
    files: str | None = None            # defaults to target `files`


@dataclass
class Config:
    name: str
    repo: Path
    files: str = "lectures/*.md"
    source: SourceConfig = field(default_factory=SourceConfig)
    prose: ProseConfig = field(default_factory=ProseConfig)
    baseline: BaselineConfig = field(default_factory=BaselineConfig)
    machine: MachineConfig = field(default_factory=MachineConfig)
    disclosure: DisclosureConfig = field(default_factory=DisclosureConfig)
    people: PeopleConfig = field(default_factory=PeopleConfig)
    review_state: ReviewStateConfig = field(default_factory=ReviewStateConfig)
    pr_channel: PrChannelConfig = field(default_factory=PrChannelConfig)
    overrides_file: str | None = None   # per-commit tier overrides (sha prefix -> tier)
    base_dir: Path = field(default_factory=Path)
    path: Path | None = None            # the config file itself, when loaded from one

    def resolve(self, p: str | None) -> Path | None:
        if p is None:
            return None
        path = Path(p).expanduser()
        return path if path.is_absolute() else (self.base_dir / path).resolve()


def _sub(cls: type, data: dict[str, Any] | None, name: str):
    data = dict(data or {})
    fields = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
    unknown = set(data) - fields
    if unknown:
        raise ConfigError(f"{name}: unknown keys {sorted(unknown)}")
    return cls(**data)


def load_config(path: str | Path) -> Config:
    path = Path(path).expanduser().resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    for key in ("name", "repo"):
        if key not in raw:
            raise ConfigError(f"{path}: missing required key {key!r}")
    known = {"name", "repo", "files", "source", "prose", "baseline", "machine",
             "disclosure", "people", "review_state", "pr_channel", "overrides"}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"{path}: unknown keys {sorted(unknown)}")
    prose = _sub(ProseConfig, raw.get("prose"), "prose")
    if prose.strategy == "script" and not prose.punctuation_map and prose.script == "Han":
        prose.punctuation_map = dict(HAN_PUNCT_MAP)
    if prose.code_patterns is None:     # `code_patterns:` with every entry commented out
        prose.code_patterns = []
    if not isinstance(prose.code_patterns, list) or not all(isinstance(x, str) for x in prose.code_patterns):
        raise ConfigError("prose.code_patterns must be a list of regex strings")
    for pat in prose.code_patterns:
        try:
            re.compile(pat)
        except re.error as e:
            raise ConfigError(f"prose.code_patterns: bad regex {pat!r}: {e}") from None
    if prose.strategy not in ("script", "source-diff"):
        raise ConfigError(f"prose.strategy must be script or source-diff, got {prose.strategy!r}")
    if prose.strategy == "source-diff":
        raise ConfigError("prose.strategy source-diff is planned but not implemented (Stage 2)")
    baseline = _sub(BaselineConfig, raw.get("baseline"), "baseline")
    if not isinstance(baseline.overrides, dict):
        raise ConfigError("baseline.overrides must be a mapping of document -> SHA prefix")
    baseline.overrides = {str(doc): sha_prefix(sha, f"baseline.overrides.{doc}")
                          for doc, sha in baseline.overrides.items()}
    if baseline.strategy not in ("script-jump", "state-file"):
        raise ConfigError(f"baseline.strategy must be script-jump or state-file, got {baseline.strategy!r}")
    machine = _sub(MachineConfig, raw.get("machine"), "machine")
    if baseline.strategy == "state-file" and not machine.state_dir:
        raise ConfigError("baseline.strategy state-file requires machine.state_dir")
    cfg = Config(
        name=str(raw["name"]),
        repo=Path(raw["repo"]),
        files=str(raw.get("files", "lectures/*.md")),
        source=_sub(SourceConfig, raw.get("source"), "source"),
        prose=prose,
        baseline=baseline,
        machine=machine,
        disclosure=_sub(DisclosureConfig, raw.get("disclosure"), "disclosure"),
        people=_sub(PeopleConfig, raw.get("people"), "people"),
        review_state=_sub(ReviewStateConfig, raw.get("review_state"), "review_state"),
        pr_channel=_sub(PrChannelConfig, raw.get("pr_channel"), "pr_channel"),
        overrides_file=raw.get("overrides"),
        base_dir=path.parent,
        path=path,
    )
    for key in ("trailers", "authors", "coauthors", "negatives"):
        val = getattr(cfg.disclosure, key)
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise ConfigError(f"disclosure.{key} must be a list of strings")
    for pat in (*cfg.disclosure.authors, *cfg.disclosure.coauthors):
        try:
            re.compile(pat)
        except re.error as e:
            raise ConfigError(f"disclosure: bad regex {pat!r}: {e}") from None
    cfg.repo = cfg.resolve(str(cfg.repo))  # type: ignore[assignment]
    if not (cfg.repo / ".git").exists():
        raise ConfigError(f"repo {cfg.repo} is not a git checkout")
    for role, tier in cfg.people.roles.items():
        if tier not in TIERS:
            raise ConfigError(f"people.roles.{role}: unknown tier {tier!r}; known: {TIERS}")
    return cfg


def load_overrides(cfg: Config) -> dict[str, str]:
    """Per-commit tier overrides: {sha_prefix: tier}. A reviewed data file, not code."""
    p = cfg.resolve(cfg.overrides_file)
    if p is None:
        return {}
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    if raw is None:   # an empty file; `[]`, `false` or `0` are errors, not "no overrides"
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: must be a mapping of SHA prefix -> tier (optionally under `overrides:`)")
    entries = raw.get("overrides", raw)
    if entries is None:   # `overrides:` with every entry commented out
        entries = {}
    if not isinstance(entries, dict):
        raise ConfigError(f"{p}: `overrides` must be a mapping of SHA prefix -> tier")
    out: dict[str, str] = {}
    for sha, val in entries.items():
        prefix = sha_prefix(sha, f"{p}: override key")
        tier = val.get("tier") if isinstance(val, dict) else val
        if tier not in TIERS:
            raise ConfigError(f"{p}: override {prefix}: unknown tier {tier!r}")
        if prefix in out:
            raise ConfigError(f"{p}: override {prefix} is listed twice")
        out[prefix] = tier
    # nested prefixes would both match one commit and only the first would ever apply
    keys = sorted(out)
    for a, b in itertools.pairwise(keys):
        if b.startswith(a):
            raise ConfigError(f"{p}: override {a} is a prefix of override {b}; both would match "
                              "the same commits and only one could apply — keep one")
    return out
