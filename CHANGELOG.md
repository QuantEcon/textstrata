# Changelog

## 0.1.0 — 2026-12-15

First release: a port of the 2026-08-04 lecture-intro.zh-cn study into a config-driven package.

### Documentation and site

- New guides: `docs/getting-started.md` (install, first config, roster, scan, reading the results) and `docs/artefacts.md` (every artefact, field by field). The README links them and shows the reference run with the human tiers.
- A project page with a live demo, published with the rendered docs by a `Pages` workflow from `site/` (`python site/build.py`; optional dependency group `site`). The demo data is by tier and category only and is regenerated with `site/make_demo_data.py`.
- Status is now alpha.
- A `Release` workflow: pushing a tag `vX.Y.Z` checks it against the package version, builds, publishes to PyPI by trusted publishing and creates the GitHub release from this file (`RELEASING.md`).
- The regression fixture no longer carries its unused `by` column, which named who committed each lecture's translation.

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

### Correctness and reproducibility
- Commits are placed after the translation moment by position in the followed history, not by comparing
  author-date strings ([#21](https://github.com/QuantEcon/textstrata/issues/21)): an edit authored in another UTC offset is no longer dropped from churn, pairs
  and review state; commits outside the history are placed by parsed datetime.
- Scan artefacts no longer depend on git configuration or git's version ([#20](https://github.com/QuantEcon/textstrata/issues/20)): user and system config are
  neutralised (trusted-directory settings are still passed through as git resolves them), output-affecting
  repository settings (colour, diff drivers and textconv, diff algorithm and order file, renames and rename
  following, blame ignore-revs, path quoting, big-file threshold, signatures, encoding) are pinned to git's
  defaults, and UTC dates are always written `+00:00`. Repositories with non-ASCII document names are now
  scanned correctly; before, such documents were mis-read as untranslated.
- Failed git calls during a scan (`git show`, `git diff`, parent blame, source-log range) are written to the
  scan log with document and commit, and `docs/method.md` says what each failure costs ([#27](https://github.com/QuantEcon/textstrata/issues/27)).
- A commit that renames a document is diffed, and for a sync blamed at the parent, under the document's
  previous path, so a renaming sync's overwrites are recorded by prior tier and its churn and pairs count only
  the lines it changed; a pure rename by a roster person is not a human touch ([#44](https://github.com/QuantEcon/textstrata/issues/44)).
- A renamed document keeps its engine record ([#47](https://github.com/QuantEcon/textstrata/issues/47)): state records under its earlier names are merged with
  the current name's for engine stamps and the `state-file` translation moment. State records are read from
  git only, never from the working tree.

### Tiers and overrides
- A document's translation moment is `ai-initial` whatever its author or subject
  ([#26](https://github.com/QuantEcon/textstrata/issues/26), decided in
  [#18](https://github.com/QuantEcon/textstrata/issues/18)): the engine's first commit of a document is the
  initial translation even when it also carries the sync signature or a bot author, so engine-managed
  repositories report a meaningful baseline. `engine_strata` entries gain `initial_commits`, the stamped
  initial drafts per engine version.
- Trailers are read from git's trailer block (the final paragraph; a `Co-authored-by` in a middle paragraph is
  no longer read), and an empty trailer value no longer swallows the next trailer ([#23](https://github.com/QuantEcon/textstrata/issues/23)). New
  `disclosure.coauthors` (AI co-author address patterns) and `disclosure.negatives` (default `none`) settings;
  `Assisted-by` is recognised in the QuantEcon configs; `human_ids` records the credited roster co-author's id,
  never a display name.
- Overrides are validated ([#22](https://github.com/QuantEcon/textstrata/issues/22)): SHA prefixes must be 7–40 hex digits, a SHA that YAML read as a number
  (unquoted `0123456`) is an error telling you to quote it, nested prefixes and non-mapping files are errors,
  and an override matching no commit, or only commits the machine and baseline rules keep, is named in the
  scan log. A per-commit override whose prefix matches more than one commit reachable from `HEAD` is
  **ignored** and reported.
- A `baseline.overrides` entry whose prefix matches no commit of its document's history, or more than one, is
  likewise ignored and reported, and the configured baseline strategy decides; before, an unmatched entry left
  the document untranslated and an ambiguous one used the newest match.

### Edit categories
- Translated headings (`##` and deeper) and sentences containing markdown links are categorised as prose
  edits, not `localise-code-label` ([#25](https://github.com/QuantEcon/textstrata/issues/25)); a heading-shaped line inside a fenced code block is still
  left to the code patterns ([#46](https://github.com/QuantEcon/textstrata/issues/46)).
- The code-line patterns behind `localise-code-label` are configurable (`prose.code_patterns`, [#25](https://github.com/QuantEcon/textstrata/issues/25)).
  **The default is empty**, so a config that does not set it gets no code labels; Python repositories should
  copy the list from `configs/quantecon/`.

### Artefacts
- `run.json` records its inputs (`source_head`; sha256 of the config, roster and overrides files; git version)
  and corpus roll-ups: churn by tier in lines and characters, machine-delivered prose lines, human-review
  coverage, and median days to first human touch ([#24](https://github.com/QuantEcon/textstrata/issues/24)).
- `overwrites.json` document entries carry their own engine stamp, and `engine_strata` credits overwrites per
  document; the top-level stamp stays ([#27](https://github.com/QuantEcon/textstrata/issues/27)).
- `engine_strata` entries gain `sync_document_rows`, the number of (document, sync) rows per engine version,
  which sums to the total `ai-sync` rows; `sync_commits` is unchanged and can sum to more than the number of
  syncs when one sync spans engine records ([#45](https://github.com/QuantEcon/textstrata/issues/45)).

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
- The main scan path (composition, overwrites, review states, freshness, the `scan` and `summary` commands) is
  tested end to end against synthetic repositories, needing no external checkout ([#19](https://github.com/QuantEcon/textstrata/issues/19)).
- `AGENTS.md` carries QuantEcon's Code of AI Use (QEP-5) and a pull-request template carries an empty
  `Assisted-by:` line ([#30](https://github.com/QuantEcon/textstrata/issues/30)).

### Removed before release
- The unused `source.files` config key ([#29](https://github.com/QuantEcon/textstrata/issues/29)): it was
  accepted but never read. A config that sets it is now rejected (`source: unknown keys ['files']`); none of the
  reference configs does.
