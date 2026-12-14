# Configuration

One YAML file per target repository. Relative paths resolve against the config file's directory.

```yaml
name: lecture-intro.zh-cn          # label used in artefacts
repo: ../repos/lecture-intro.zh-cn # local git checkout to scan
files: "lectures/*.md"             # documents (git ls-files glob)
source:
  repo: ../repos/lecture-python-intro   # optional: the source-language checkout (freshness)
prose:
  strategy: script                 # script | source-diff (planned)
  script: Han                      # Han, Arabic, Malayalam, Devanagari, Cyrillic, Greek, Hangul, Hiragana, Katakana
  # script_regex: "[...]"          # custom character class instead of `script`
  threshold: 0.05                  # script ratio that marks the translation moment
  # punctuation_map: {",": "，"}   # width normalisation; defaults to a Han map for script: Han
baseline:
  strategy: script-jump            # script-jump | state-file (state-file needs machine.state_dir:
                                   # the moment is the first revision of the document's state file)
  overrides:                       # document -> sha prefix, when the strategy picks the wrong revision
    lectures/long_run_growth.md: cd9808c
machine:
  bots: ['\[bot\]', 'dependabot', 'github-actions']     # author/e-mail regexes (AI agents excluded, see disclosure)
  sync: ['\[translation-sync\]', '\[action-translation\]', 'resync']   # subject regexes
  state_dir: .translate/state      # optional: per-document state files (freshness, provenance)
  require_state_change: false      # when true, a sync must also touch state_dir to count
disclosure:
  trailers: [AI-Assisted]          # commit trailers that mark AI assistance
  authors: ['copilot-swe-agent']   # AI coding agents: ai-assisted, never ai-sync
people:
  roster: ../team/reviewers.yml    # people file, see below
  roles: {editor: human-editor, translator: human-translator}
review_state:
  stale_after_syncs: 3             # machine syncs since the last human touch -> audit-stale
  min_prose_lines: 1               # prose lines a roster commit must change to count as a touch
pr_channel:                        # optional: enables `collect-pr` (network; gh auth required)
  repo: QuantEcon/lecture-intro.zh-cn   # owner/name slug — the checkout's remote may be a fork
  # since: 2026-03-01              # skip review comments created before this date
overrides: overrides/intro-zh-cn.yml   # per-commit tier overrides (reviewed data file)
```

## People roster

```yaml
people:                       # `reviewers:` is accepted as an alias
  - id: HumphreyYang          # `handle:` is accepted as an alias
    role: editor              # mapped to a tier via people.roles
    emails: [39026988+HumphreyYang@users.noreply.github.com, u6474961@anu.edu.au]
    names: [Humphrey Yang]    # informational only; never used for resolution
```

Resolution is by e-mail, then by the handle embedded in a GitHub noreply address. Anyone not resolved is `ai-assisted` by default; list unresolved authors from `commits.jsonl` and either add them to the roster or leave them — the default-deny is deliberate.

## Per-commit overrides

```yaml
overrides:
  8b97f8a: {tier: seed, note: "English seed commit that predates translation"}
  18d9991: human-translator   # shorthand
```

Overrides apply after the machine and baseline rules (which they cannot reclassify) and before the author rules. Keep them few and annotated: every entry is a claim that the rules got a commit wrong.

## SHA prefixes

Every SHA in an overrides file key and in `baseline.overrides` is a prefix of **7 to 40 hex digits**; shorter prefixes and non-hex values are a config error, and upper case is folded to lower case. Two keys of one overrides file where one is a prefix of the other (`fbe627f` and `fbe627f72`) are a config error: both would match the same commit and only one could apply. An empty overrides file, or one whose `overrides:` is empty (every entry commented out), means no overrides; any other non-mapping value (`overrides: []`, `false`, `0`) is a config error. `textstrata scan` reports any of these errors as `config error: …` with exit status 2, before writing any artefact. **Quote an all-digit SHA**: YAML reads an unquoted `0123456` as the octal number 42798 (and `1234567` as an integer), which would never match a commit, so a SHA that arrives as a number is a config error that says to quote it (`'0123456': seed`).

An entry that cannot apply is named in the scan log, never silently ignored:

- a per-commit override that matches no commit in the scanned histories, or more than one commit reachable from `HEAD` (the override is then **ignored**, since it does not say which commit was reviewed; every reachable commit counts, merges and commits to other files included, so the answer does not depend on which documents are scanned), or only commits that the machine and baseline rules keep;
- a `baseline.overrides` entry that matches no commit in its document's history (the document is then untranslated) or more than one (the newest is used).
- a `baseline.overrides` entry for a document that is not among the scanned `files` (a typo, a renamed or deleted document); it is ignored.

Lengthen an ambiguous prefix; delete or correct an unmatched one.
