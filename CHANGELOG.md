# Changelog

## 0.1.0 — unreleased

First release: a port of the 2026-08-04 lecture-intro.zh-cn study into a config-driven package.

### Scan and method
- Config-driven scan of one target repository: provenance tiers by documented precedence, prose-only blame,
  edit pairs and recurring substitutions, overwrite analysis, derived review state, freshness from state files.
- Two baseline strategies, validated at load (an unknown value is a config error):
  - `script-jump`: the translation moment is the first revision whose target-script ratio reaches the threshold.
  - `state-file` ([#1](https://github.com/QuantEcon/textstrata/issues/1)): the moment is the first revision of
    the document's state file — the engine's own record. Requires `machine.state_dir`; a document without a state
    file is untranslated under it. The programming.zh-cn reference config adopts it.
- Character-level churn ([#4](https://github.com/QuantEcon/textstrata/issues/4)): `chars_changed` per pair,
  `prose_chars_added`/`prose_chars_deleted` per commit and `prose_char_churn_by_tier` per document, so F1 can be
  read per 1,000 characters as well as per 1,000 lines.
- Engine-version strata ([#2](https://github.com/QuantEcon/textstrata/issues/2)): each `ai-sync` commit is stamped
  with `engine_model`/`engine_tool_version` from the state-file history (the record written by or immediately
  after the commit), `run.json` carries per-version totals (`engine_strata`), and `overwrites.json` entries are
  stamped the same way; syncs with no record read `unrecorded`.
- Unpaired additions and deletions are prose-gated ([#14](https://github.com/QuantEcon/textstrata/issues/14)): an
  unpaired line with no target-script content is categorised `code-or-markup`, not `addition`/`deletion`, so the
  omission taxonomy counts prose only. The total pair count is unchanged — only categories shift.

### PR-API channel
- New optional `collect-pr` command ([#5](https://github.com/QuantEcon/textstrata/issues/5)), the package's only
  network-touching code: records review comments and suggestion fences per document into
  `pr_channel.jsonl`/`pr_channel.json` — the human signal squash merges and closed-unmerged PRs hide from git.
  `scan` neither reads nor writes the channel; nothing is blended into blame.

### Reference configuration and tests
- QuantEcon reference configs for lecture-intro.zh-cn, lecture-python.zh-cn and lecture-python-programming.zh-cn.
- Reviewed tier-override file for lecture-python.zh-cn (preparation for
  [#1](https://github.com/QuantEcon/textstrata/issues/1)): the probable whole-file AI passes inside the 2025
  hand-translation campaign, derived by rule and adjudicated from their before/after pairs, so human churn is not
  inflated by regenerated files committed under roster names.
- Regression test reproducing the study's per-lecture numbers on the pinned lecture-intro.zh-cn checkout.

### Removed before release
- The unused `source.files` config key ([#29](https://github.com/QuantEcon/textstrata/issues/29)): it was
  accepted but never read. A config that sets it is now rejected (`source: unknown keys ['files']`); none of the
  reference configs does.
