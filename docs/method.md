# Method

*How textstrata turns git history into metrics, and what the numbers can and cannot say.*

## Two axes

Every change is classified on two independent axes:

- **Who** — the *provenance tier* of the commit's author: `ai-initial` (the machine's first draft of a document), `ai-sync` (a machine re-sync), `ai-assisted` (disclosed AI assistance, AI coding agents, and by default anyone not on the roster), `human-editor`, `human-translator` (roster roles), `seed` (content predating translation).
- **What** — the *category* of a before/after line pair: `terminology`, `fluency`, `retranslation`, `addition`, `deletion`, `punctuation-width`, `code-or-markup`, `localise-code-label`. A mapping table (`pairs.CATEGORY_MAP`) folds these into the broader taxonomy terminology / accuracy / fluency / style / formatting / omission. *Accuracy* (a meaning change) cannot be separated from fluency by a string rule and is left to human adjudication.

Keeping the axes separate is what lets a translator's fix to a code comment be counted as "translator" and as "formatting" without a special class for it.

## Tier precedence

Rules are applied in order; the first match wins. Content rules come before author rules, so a machine draft committed under a person's name is still machine.

1. The document's translation moment → `ai-initial`, whatever its author or subject: the commit that landed the machine's first draft is the initial translation even when it also carries the sync signature or a bot author, as it does in repositories the engine has managed from the start ([#18](https://github.com/QuantEcon/textstrata/issues/18), option A).
2. Bot author (other than a declared AI agent), or the machine's sync signature (subject regexes; optionally also a change under the state directory) → `ai-sync`. Every sync-signed commit other than a translation moment stays here. Per-commit overrides (a reviewed data file) apply after this rule and may not reclassify rules 1–2.
3. Disclosed AI assistance — a configured disclosure trailer (`AI-Assisted:`, `Assisted-by:`) whose value is not a declared negative (`none`), a `Co-authored-by:` line whose e-mail or handle matches `disclosure.coauthors` (an AI co-author), or an AI-agent author → `ai-assisted`. Trailers are read from git's own trailer block (`%(trailers:only,unfold)`): the message's final paragraph, accepted when it is all trailers or at least 25% trailer lines including a recognised one (the disclosure keys and `Co-authored-by` are declared recognised, so a disclosure followed by free text still counts). A body line that merely looks like `Key: value`, or a `Co-authored-by:` in a middle paragraph, is not read; before this rule a regex read such lines anywhere in the body. Co-author patterns are matched against the address in `<…>` (or a single-word handle), never the display name. Rule 3 outranks 4–5: an AI co-author on a roster member's commit makes it `ai-assisted`.
4. Author e-mail (or GitHub noreply handle) resolves to roster role `editor` → `human-editor`
5. …to role `translator` → `human-translator`. A roster member named in a `Co-authored-by:` trailer on an otherwise non-roster commit is credited (the path for reviewers without accounts), and that member's roster id is what `human_ids` records — never a display name.
6. Commit precedes the translation moment → `seed`
7. Anything else → `ai-assisted` (default-deny: a maintainer reviewing with AI assistance is not human signal)

## The translation moment

Strategy `script-jump`: the first revision at which the document's ratio of target-script characters (whitespace removed) reaches `prose.threshold` (default 5%). This is computed from content, not commit messages, and survives generic PR titles.

Strategy `state-file`: the first revision of the document's per-document state file (`machine.state_dir/<name>.yml`, renames followed; for a renamed document, its merged record as described under *Engine-version strata*) marks the moment — the engine's own record that it created the translation, available in repositories that are engine-managed from the start. When the engine landed the document and its state file as adjacent single-file commits, the moment is the last document revision not after the state file's creation. A document with no state file is untranslated under this strategy, and the scan log says so.

A commit is before or after the moment by its position in the document's followed history (`git log --follow --topo-order`, so no commit is listed before its parent whatever the committer clocks say), and "syncs since the last human touch" are counted the same way; author dates carry the author's UTC offset and are never compared as text. The first and last human touch are likewise the first and last in that order; an author date skewed before the translation moment counts as zero days to first touch. A commit outside that history (one blame reaches by another path, such as a merge) is placed by its author date, compared as an instant.

Under both strategies, documents whose history defeats the rule (a discarded draft, a regenerated translation, a missing state file) take a per-document override in `baseline.overrides`.

## Prose-only measurement

All stock metrics count **lines containing the target script**. On raw lines most of a translated repository blames to the untranslated seed — code, maths, directives and blank lines pass through translation unchanged — so the prose restriction is what makes "whose words does the reader see" honest. For Latin-script targets no script signal exists; the planned `source-diff` strategy will define prose as lines differing from the aligned source.

## Metrics

| | Metric | Definition |
|---|---|---|
| S1 | Composition | prose lines at HEAD by tier of last author (`git blame -w -M`) |
| S2 | Baseline survival | S1's `ai-initial` share; plus `difflib` similarity of the initial translation to HEAD. In a repository the engine has managed since a document's first translation, the translation moment is the engine's own first draft (its state file's creation, `state-file` strategy), so this is the share of the reader's prose still as the engine first delivered it, and `ai-sync` is what later engine re-syncs replaced. Where the engine took over a document translated before it (pre-engine history), the state file is first written by a later resync, and that resync becomes the moment and so `ai-initial`; a `baseline.overrides` entry corrects such a document |
| S3 | Derived review state | `machine-only` (no prose-changing roster commit since translation) → `human-touched` → `audit-stale` (≥ `review_state.stale_after_syncs` machine syncs since the last touch) |
| S4 | Freshness | source commits since the `source-sha` of the state file at HEAD, read from git (only with a source repo and state directory) |
| F1 | Human churn | prose lines added + deleted by roster-tier commits, per document — also in changed characters; normalise by machine-delivered lines or characters, against the engine strata below |
| F2 | Overwrites | for each `ai-sync` commit, the prose lines it deleted, blamed at the parent, counted by prior tier |
| F3 | Edit categories | pair counts by category and taxonomy bucket |
| F4 | Recurring substitutions | short `(before, after)` replacements inside terminology / fluency / width pairs, counted across the corpus |
| F5 | Time to first human touch | days from the translation moment to the first prose-changing roster commit |
| F6 | Human-review coverage | documents with a human touch / translated documents |

## Engine-version strata

Each `ai-sync` commit, and each translation-moment (`ai-initial`) commit for which the rule below
finds a state record, is stamped (`engine_model`, `engine_tool_version` in `commits.jsonl`) from the
document's state-file history: the record written by the commit or its wave (the first revision
at-or-after the commit, accepted within two days — exact for the engine's commit modes,
state-with-document and state-in-an-adjacent-commit), otherwise the record last in force. `run.json` aggregates
the machine's work per version (`engine_strata`: `sync_commits` counts `ai-sync` commits, `sync_document_rows`
their document-rows, and `initial_commits` stamped initial drafts, so a version that only drafted still
appears; the remaining totals are re-sync work only: prose and character churn, overwritten prose by prior
tier), in order of first appearance, and `overwrites.json` entries carry the same stamp.
A sync with no state record — pre-engine history, or a document the engine does not track — reads
`unrecorded`; a state file that itself says `model: unknown` keeps that literal value, so the two cases
stay distinguishable. An initial draft whose record has only one of `model` and `tool-version` is counted with the other
`unrecorded`, as a sync would be. An initial draft with no state record (a translation that predates the engine),
or whose record has neither field, carries no stamp and is not counted in any stratum.

Two counts of sync work are given per stratum. `sync_commits` is the number of distinct sync commits
with at least one document stamped with that version, so a sync whose documents carry different records
is counted once in each stratum it spans, and the strata's `sync_commits` can sum to more than the number
of sync commits. `sync_document_rows` is the number of (document, sync commit) rows stamped with that
version; every `ai-sync` row in `commits.jsonl` falls in exactly one stratum, so `sync_document_rows` sums
across strata to the total number of `ai-sync` rows.

A sync that touches several documents is stamped per document, from each document's own state file:
`overwrites.json` carries the stamp on every document entry (the top-level stamp on each sync is the
first document's, kept for compatibility), and `engine_strata` credits each document's overwritten prose
to that document's version. State files are matched by file name (`<state_dir>/<name>.yml`), not by
path, and the record follows the document through renames. The names it may be filed under are the
document's current name, then the earlier names in its followed history, newest first; an earlier name
that is the current name of another scanned document is skipped, because that record belongs to that
document. The merged record is the state-file history of the newest of these names that has one in git,
preceded by each earlier name's revisions dated before the first revision taken from the next-newer name.
The engine stamps and the `state-file` translation moment use the merged record; freshness uses the
newest name with a state file at HEAD. A document that was never renamed has exactly its state file's
history. Only git is read, never the working tree, so untracked or uncommitted state files change nothing.
The limit: documents that have shared a name share a record. Two documents with one name in different
folders share one; and only the current names of scanned documents are skipped, so a record filed under
an earlier name by a document that no longer carries it, or that lies outside `files`, is still taken.

A commit that renames a document is measured against the document's previous path — the path of the
preceding commit in its followed history: its diff compares the old path at the parent with the new path
at the commit, and a renaming sync's overwrites are blamed at the parent under the old path. Its churn,
pairs and overwrites therefore count only the lines it changed, as for any other commit. A rename alone
changes no prose, so a roster person's pure rename is not a human touch (it does not set
`first_human_touch` or move `review_state`).

A git call that fails during a scan is written to the scan log with the document and commit, so a gap
in the numbers is visible, and the scan carries on. What is lost depends on the call:

- a failed `git diff` of a commit drops the commit's whole contribution to that document: prose churn,
  line pairs and categories, and for a sync its overwrite evidence (its row in `commits.jsonl` stays,
  with zero prose counts);
- a failed blame at a sync's parent loses only the overwrite evidence: the sync's prose churn is already
  counted, but the document is missing from that sync in `overwrites.json` and from its stratum's
  overwrite counts;
- a failed `git show` reads the file as empty: in the translation-moment search that commit is not taken
  as the moment and the search moves on; at HEAD `lines_head` reads 0, and at HEAD or the translation
  commit `similarity_initial_head` stays null; an unreadable state-file revision is an empty record, so
  the syncs it would date read `unrecorded`;
- a failed source-log range leaves `pending_commits` null (unknown), not zero.

## The run record

`run.json` records what the run depended on, so it can be reproduced: `head` (the scanned checkout),
`source_head` (the source checkout's HEAD, `null` without one), and under `inputs` the sha256 of the
config, roster and overrides files' contents (`config_sha256`, `roster_sha256`, `overrides_sha256`;
`null` when the run had no such file) and `git_version` (blame and rename detection vary between git
versions). Apart from `scanned_at`, nothing in it depends on when the scan ran.

It also carries the corpus roll-ups of the per-document flow metrics, over translated documents:
`prose_churn_by_tier` and `prose_char_churn_by_tier` (F1's numerators, summed), `machine_delivered_prose_lines`
(F1's denominator: prose lines in each document's initial translation plus prose lines added by `ai-sync`
commits after it — a line a sync rewrites counts as delivered again), `human_touched_documents` and
`human_review_coverage_pct` (F6), and `median_days_to_first_human_touch` (F5, over touched documents,
always a float; `null` when none is). A `source.repo` that is missing or not a git checkout gives a `null`
`source_head` (and `null` `pending_commits` for every document) and a line in the scan log, not a
failed scan. No per-person field is rolled up.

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
- **Git configuration** does not reach the artefacts: every git call runs with user and system configuration switched off and with colour, diff drivers and textconv, the diff algorithm, rename detection, blame's ignore-revs list path quoting, the big-file threshold, the diff order file and rename following fixed on the command line (`git.PINNED`), and `%aI` dates written with `+00:00` rather than `Z` for UTC whatever git's version, so a repository's own configuration cannot change the output either. Only the user's and system's `safe.directory` entries are carried over (read by git itself, includes followed and empty resets kept), because they decide whether git reads a repository at all, never what it prints. One residue: git reads attributes from the checkout, not from the scanned commit, so a `-diff` or `binary` attribute in `.git/info/attributes`, or in an untracked or locally modified working-tree `.gitattributes` (machine-local state, not configuration), still makes numstat report a document as binary, which zeroes `adds`/`dels` in `commits.jsonl`; prose metrics come from `-U0` diffs under `--text` and are unaffected.
- **Pre-engine history** has no recorded engine version and lands in the `unrecorded` stratum; do not read its rates as the shipping engine's.

## Provenance of the method

Ported from the 2026-08-04 study of QuantEcon/lecture-intro.zh-cn ([report and scripts](https://github.com/QuantEcon/project-translation/tree/main/research/2026-08-04-intro-zh-cn-lifecycle-from-git)); `tests/test_regression.py` reproduces its per-lecture numbers on the pinned checkout. Two deliberate departures: *who* and *what* are separate axes (the study's `human_technical` mixed them), and a "human touch" is any prose-changing roster commit rather than a commit whose subject reads as translation editing — so time-to-first-touch is shorter than the study's 149-day median by design.
