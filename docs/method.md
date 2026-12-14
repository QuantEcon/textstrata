# Method

*How textstrata turns git history into metrics, and what the numbers can and cannot say.*

## Two axes

Every change is classified on two independent axes:

- **Who** — the *provenance tier* of the commit's author: `ai-initial` (the machine's first draft of a document), `ai-sync` (a machine re-sync), `ai-assisted` (disclosed AI assistance, AI coding agents, and by default anyone not on the roster), `human-editor`, `human-translator` (roster roles), `seed` (content predating translation).
- **What** — the *category* of a before/after line pair: `terminology`, `fluency`, `retranslation`, `addition`, `deletion`, `punctuation-width`, `code-or-markup`, `localise-code-label`. A mapping table (`pairs.CATEGORY_MAP`) folds these into the broader taxonomy terminology / accuracy / fluency / style / formatting / omission. *Accuracy* (a meaning change) cannot be separated from fluency by a string rule and is left to human adjudication.

Keeping the axes separate is what lets a translator's fix to a code comment be counted as "translator" and as "formatting" without a special class for it.

## Tier precedence

Rules are applied in order; the first match wins. Content rules come before author rules, so a machine draft committed under a person's name is still machine.

1. Bot author (other than a declared AI agent), or the machine's sync signature (subject regexes; optionally also a change under the state directory) → `ai-sync`
2. The document's translation moment → `ai-initial`. Per-commit overrides (a reviewed data file) apply here and may not reclassify rules 1–2.
3. Disclosed AI assistance — a configured trailer (`AI-Assisted:`), or an AI-agent author → `ai-assisted`
4. Author e-mail (or GitHub noreply handle) resolves to roster role `editor` → `human-editor`
5. …to role `translator` → `human-translator`. A roster member named in a `Co-authored-by:` trailer on an otherwise non-roster commit is credited (the path for reviewers without accounts).
6. Commit precedes the translation moment → `seed`
7. Anything else → `ai-assisted` (default-deny: a maintainer reviewing with AI assistance is not human signal)

## The translation moment

Strategy `script-jump`: the first revision at which the document's ratio of target-script characters (whitespace removed) reaches `prose.threshold` (default 5%). This is computed from content, not commit messages, and survives generic PR titles.

Strategy `state-file`: the first revision of the document's per-document state file (`machine.state_dir/<name>.yml`, renames followed) marks the moment — the engine's own record that it created the translation, available in repositories that are engine-managed from the start. When the engine landed the document and its state file as adjacent single-file commits, the moment is the last document revision not after the state file's creation. A document with no state file is untranslated under this strategy, and the scan log says so.

Under both strategies, documents whose history defeats the rule (a discarded draft, a regenerated translation, a missing state file) take a per-document override in `baseline.overrides`.

## Prose-only measurement

All stock metrics count **lines containing the target script**. On raw lines most of a translated repository blames to the untranslated seed — code, maths, directives and blank lines pass through translation unchanged — so the prose restriction is what makes "whose words does the reader see" honest. For Latin-script targets no script signal exists; the planned `source-diff` strategy will define prose as lines differing from the aligned source.

## Metrics

| | Metric | Definition |
|---|---|---|
| S1 | Composition | prose lines at HEAD by tier of last author (`git blame -w -M`) |
| S2 | Baseline survival | S1's `ai-initial` share; plus `difflib` similarity of the initial translation to HEAD |
| S3 | Derived review state | `machine-only` (no prose-changing roster commit since translation) → `human-touched` → `audit-stale` (≥ `review_state.stale_after_syncs` machine syncs since the last touch) |
| S4 | Freshness | source commits since the state file's `source-sha` (only with a source repo and state directory) |
| F1 | Human churn | prose lines added + deleted by roster-tier commits, per document — also in changed characters; normalise by machine-delivered lines or characters, against the engine strata below |
| F2 | Overwrites | for each `ai-sync` commit, the prose lines it deleted, blamed at the parent, counted by prior tier |
| F3 | Edit categories | pair counts by category and taxonomy bucket |
| F4 | Recurring substitutions | short `(before, after)` replacements inside terminology / fluency / width pairs, counted across the corpus |
| F5 | Time to first human touch | days from the translation moment to the first prose-changing roster commit |
| F6 | Human-review coverage | documents with a human touch / translated documents |

## Engine-version strata

Each `ai-sync` commit is stamped (`engine_model`, `engine_tool_version` in `commits.jsonl`) from the
document's state-file history: the record written by the commit or its wave (the first revision
at-or-after the commit, accepted within two days — exact for the engine's commit modes,
state-with-document and state-in-an-adjacent-commit), otherwise the record last in force. `run.json` aggregates
the machine's work per version (`engine_strata`: sync commits, prose and character churn, overwritten
prose by prior tier), in order of first appearance, and `overwrites.json` entries carry the same stamp.
A sync with no state record — pre-engine history, or a document the engine does not track — reads
`unrecorded`; a state file that itself says `model: unknown` keeps that literal value, so the two cases
stay distinguishable.

## The PR-API channel

Squash merges hide in-PR human cleanup and closed-unmerged PRs carry review comments no commit records.
The optional `collect-pr` command (the package's only network-touching code; requires an authenticated
`gh`) records review comments and suggestion fences per document into `pr_channel.jsonl` — author
resolved to a roster role by GitHub login, bot reviewers flagged rather than dropped, suggestion fences
carrying an extracted before/after pair — with a summary in `pr_channel.json`. The channel is a separate
human-signal series: `scan` neither reads nor writes it, so scan determinism is untouched, and nothing is
blended into blame; joins happen downstream on document path. Design of record: [#5](https://github.com/QuantEcon/textstrata/issues/5).

## Known limits

- **Squash merges** hide human work done inside a machine-drafted PR. `ai-initial` means *as landed*; human effort is a lower bound.
- **Last-toucher blame** credits a whole line to whoever changed one character of it. Human shares are an upper bound at line granularity; churn is therefore also reported in changed characters (`chars_changed` per pair, `prose_chars_added`/`prose_chars_deleted` per commit, `prose_char_churn_by_tier` per document), where a one-character fix counts as one character. Counts come from `SequenceMatcher` opcodes over the paired lines' raw text; unpaired additions and deletions count the full line.
- **Line pairing** inside rewritten paragraphs is heuristic (similarity-matched within a hunk). Category counts are indicative. Unpaired lines with no target-script content — code, maths, markup, metadata arriving or leaving — are categorised `code-or-markup`, not `addition`/`deletion`, so the omission taxonomy counts prose only.
- **Code labels**: a pair whose old line has no target script and whose new line does is `localise-code-label` when the old line looks like code: one of the configured `prose.code_patterns` matches it. The default is empty, so the category is used only where a configuration supplies patterns; the QuantEcon configurations list a code fence, a template brace, any `=`, `[`, `]`, Python's keywords, plotting and array call prefixes, decorators and `#` comments. Two markdown rules apply before the patterns, whatever they are (they assume markdown documents): a heading of level 2 or more with at most three leading spaces (`## Overview` → `## 概述`) is never code unless it sits inside a fenced code block, and inline links and images (`[text](url)`, but not a `[` directly after an identifier character in any script, `]` or `)`, which is indexing such as `results[k](t)` or `α[k](t)`; the destination may contain escaped parentheses and one level of balanced ones, `Guide_(v2)`) are masked with a placeholder character before the test — so translated headings and linked sentences are categorised as prose edits, and a word after a leading link is not put to the patterns as the start of the line. Link-shaped text inside a quoted string in code position, a quote directly after `(`, `=`, `[` or `{` (`print('[a](b)')`), is string content and is not masked. Whether the old line sits inside a fence is read from the file at the commit's parent (the old side of the diff), so a `## ` comment in a code cell, at any indentation, is left to the patterns like any other line rather than exempted as a heading (lecture-intro.zh-cn has such comments at HEAD: `lectures/markov_chains_I.md:1187`, `lectures/complex_and_trig.md:309`). Fences follow CommonMark, with lines counted on `\n` as git counts them: a line of three or more backticks or tildes with up to three leading spaces opens a block, closed by a fence of the same character at least as long; an unclosed fence runs to the end of the file. Tabs are expanded to four-column stops before indentation is measured. An opener directly after a single list marker (```` - ```python ````; also `*`, `+`, `1.`, `1)`), or on its own line at a list item's content indent plus up to three spaces (`- step`, then ```` ```python ```` two spaces in), opens a block in that list item: its closer sits at the item's content indent (plus up to three spaces), and a non-blank line indented less than that ends the item and the block. An item is taken to end at the first non-blank line outside a fence indented less than its content, so a lazy continuation line (an unindented line continuing the item's paragraph) ends it early, and a fence opened after it is read as a top-level one. Every fence counts, whatever its info string: MyST directives are ordinary backtick fences, so `{code-cell}` is handled, but so is a directive whose body is markdown (```` ```{note} ````, `{exercise}`, `{prf:…}`) — a heading-shaped line inside one is read like a code line, and its translation is `localise-code-label` under the QuantEcon patterns. Directives rarely hold section headings, and lecture-intro.zh-cn has no heading-shaped line in a non-code fence at HEAD; telling the two apart would need a configured list of info strings whose bodies are prose. Not recognised: indented code blocks (four spaces), fences inside block quotes, and fences after two markers (```` - - ``` ````). A `## ` line in the first two is indented or quoted, so the heading rule does not match it in the first place; the limit matters only if such a structure leaves a fence-shaped line that is mistaken for an opener or closer. With the QuantEcon patterns, a level-1 `# ` line and an indented `## ` line are read as code anywhere (level-1 headings are document titles, almost always translated in the initial draft, while `# ` comments are common in Python lectures); with no patterns configured neither is, and a fenced `## ` line is then not code either. Reference-style links (`[x][ref]`), links whose text contains brackets (`[a [b] c](u)`) and destinations with parentheses nested two deep are not recognised as links, so their brackets are still put to the patterns (and count as code under one that matches brackets, as the QuantEcon list does). A link in prose directly inside `("…")` or after `="` is taken for a code string and not masked; a quoted string opened elsewhere (`f(x, '[a](b)')`) is not recognised as one, so link-shaped text in it is masked.
- **Identity** is resolved by e-mail and GitHub noreply handle only; display names are ignored. Unresolved authors fall to `ai-assisted` and should be reviewed in `commits.jsonl`.
- **Pre-engine history** has no recorded engine version and lands in the `unrecorded` stratum; do not read its rates as the shipping engine's.

## Provenance of the method

Ported from the 2026-08-04 study of QuantEcon/lecture-intro.zh-cn ([report and scripts](https://github.com/QuantEcon/project-translation/tree/main/research/2026-08-04-intro-zh-cn-lifecycle-from-git)); `tests/test_regression.py` reproduces its per-lecture numbers on the pinned checkout. Two deliberate departures: *who* and *what* are separate axes (the study's `human_technical` mixed them), and a "human touch" is any prose-changing roster commit rather than a commit whose subject reads as translation editing — so time-to-first-touch is shorter than the study's 149-day median by design.
