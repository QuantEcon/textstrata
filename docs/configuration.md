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
  trailers: [AI-Assisted]          # commit trailers that mark AI assistance (read from git's trailer block)
  negatives: [none]                # trailer values that disclose nothing (case-insensitive; default [none])
  authors: ['copilot-swe-agent']   # AI coding agents: ai-assisted, never ai-sync
  coauthors: []                    # regexes on the e-mail (or bare handle) of a Co-authored-by line
                                   # that mark an AI co-author, e.g. ['^noreply@anthropic\.com$'];
                                   # matched against the address only, never the display name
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

## Disclosure

Trailers are taken from the commit message's trailer block as git itself parses it (`%(trailers:only,unfold)`, folded lines joined). The block is the message's **final paragraph**, and git accepts it only when it is entirely trailers, or at least 25% trailer lines including a recognised one; every key in `disclosure.trailers`, and `Co-authored-by`, is declared to git as recognised, so `Assisted-by: Claude Code` followed by a free-text line is still read. Anything outside the final paragraph is not read: a line such as `Note: see below` in the body is not a trailer, and neither is a `Co-authored-by:` line in a middle paragraph (as in some GitHub squash-merge bodies, `* fix` / `Co-authored-by: …` / `* tidy`). A commit is `ai-assisted` (rule 3, which outranks the roster roles) when it carries one of `disclosure.trailers` with a value other than a `disclosure.negatives` entry (`Assisted-by: none` is the explicit statement that no AI was used), or a `Co-authored-by:` line whose address matches one of `disclosure.coauthors`. The pattern is searched, case-insensitively, in the address: the last `<…>` anywhere in the value (so `Name <addr> (via web)` works), or the value itself when it is a single-word handle. A value with neither (a bare display name) has no address and never matches; the display name is never consulted. `coauthors` is empty by default; the QuantEcon configurations list Anthropic's and GitHub Copilot's no-reply addresses.

## Per-commit overrides

```yaml
overrides:
  8b97f8a: {tier: seed, note: "English seed commit that predates translation"}
  18d9991: human-translator   # shorthand
```

Overrides apply after the machine and baseline rules (which they cannot reclassify) and before the author rules. Keep them few and annotated: every entry is a claim that the rules got a commit wrong.
