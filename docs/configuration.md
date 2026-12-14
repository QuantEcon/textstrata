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
  # code_patterns: []              # regexes marking a line as code; empty by default, see below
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

## Code-line patterns

`prose.code_patterns` is a list of regular expressions, searched in a line; a pair whose old line has no target script, matches one of them, and whose new line has target script is categorised `localise-code-label` (a code label or comment being translated) rather than a prose edit. Before matching, a markdown heading of level 2 or more (at most three leading spaces) outside a fenced code block is exempt and inline links and images (`[text](url)`, not indexing such as `results[k](t)`, nor link-shaped text in a quoted code string such as `print('[a](b)')`) are each replaced by the placeholder character U+FFFC, which a pattern should not match, so headings and linked sentences stay prose edits; these two rules assume markdown documents. The default is **empty**: the tool assumes nothing about a project's markup or language, so a config that does not set `prose.code_patterns` gets no `localise-code-label` pairs at all; they are categorised as prose edits instead (on lecture-intro.zh-cn, 80 → 0, with terminology 1380 → 1422, fluency 1233 → 1253, retranslation 376 → 394). **This is a change from the list that was built in before it became configurable.** A configuration for Python documents should copy the list below to keep its counts; the QuantEcon configurations use:

```yaml
prose:
  code_patterns: ['^\s*(import |from |def |class )', '^\s*(plt\.|ax\.|fig|np\.|pd\.)', '^\s*[@#]',
                  '^\s*`{3}', '^\s*(\}\}|\{\{)', '[=\[\]]']
```

Each entry must compile as a regular expression; a bad one is a config error.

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
