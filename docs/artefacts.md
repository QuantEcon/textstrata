# Artefacts

*What a scan writes, file by file and field by field.*

`textstrata scan CONFIG -o OUT` writes six files to `OUT`. They are plain JSON, JSON Lines and CSV, encoded as UTF-8, and are meant to be read by dashboards and reports: textstrata itself renders nothing. Apart from `scanned_at` in `run.json`, every value is a function of the scanned checkout, the config, the roster and the overrides.

| File | One record per | Use it for |
|---|---|---|
| [`run.json`](#runjson) | scan | corpus totals and the record of what the run depended on |
| [`documents.json`](#documentsjson) | document | composition, survival, review state |
| [`commits.jsonl`](#commitsjsonl) | document and commit | tiers, churn, engine stamps; checking classification |
| [`pairs.jsonl`](#pairsjsonl) | before and after line pair | edit categories, examples |
| [`substitutions.csv`](#substitutionscsv) | recurring replacement | glossary and prompt candidates |
| [`overwrites.json`](#overwritesjson) | machine sync | whose prose each re-sync replaced |

Tiers are `ai-initial`, `ai-sync`, `ai-assisted`, `human-editor`, `human-translator` and `seed`. A map keyed by tier holds only the tiers that occur.

> **Publishing.** `commits.jsonl` holds author names and e-mail addresses, and `documents.json` holds roster ids (`human_ids`). They exist for project management. Publish metrics by tier and category; do not publish those fields.

## run.json

| Field | Meaning |
|---|---|
| `textstrata` | version that wrote the run |
| `config` | the config's `name` |
| `repo`, `head` | the scanned checkout and its HEAD commit |
| `source_head` | HEAD of the source-language checkout; `null` without one |
| `scanned_at` | when the scan ran; the only time-dependent value |
| `documents`, `translated` | documents matched by `files`, and how many have a translation moment |
| `prose_lines` | prose lines at HEAD, over translated documents |
| `composition`, `composition_pct` | those lines by tier of last author, as counts and percentages |
| `review_state` | documents by derived review state |
| `pairs`, `pair_categories` | edit pairs, in total and by category |
| `recurring_substitutions` | rows in `substitutions.csv` |
| `engine_strata` | the machine's re-sync work per engine version, see below |
| `tiers` | the tier vocabulary |
| `inputs` | `config_sha256`, `roster_sha256`, `overrides_sha256` (`null` without the file) and `git_version` |
| `prose_churn_by_tier`, `prose_char_churn_by_tier` | prose lines, and characters, added plus deleted after translation, by tier |
| `machine_delivered_prose_lines` | prose lines in each initial translation plus prose lines added by later syncs; the denominator for human churn |
| `human_touched_documents`, `human_review_coverage_pct` | documents with a human touch, and their share of translated documents |
| `median_days_to_first_human_touch` | over touched documents; `null` when there are none |

Each entry of `engine_strata`:

| Field | Meaning |
|---|---|
| `model`, `tool_version` | the engine record, from the document's state file; `unrecorded` where there is none |
| `sync_commits` | distinct sync commits with a document stamped with this version |
| `sync_document_rows` | document and sync rows stamped with this version; sums across strata to all `ai-sync` rows |
| `initial_commits` | initial drafts stamped with this version |
| `prose_churn`, `prose_char_churn` | re-sync churn, in lines and characters |
| `overwrote_prose_by_prior_tier` | prose lines these syncs deleted, by tier of the line's previous author |

## documents.json

An object keyed by document path.

| Field | Meaning |
|---|---|
| `path` | the document |
| `translated` | whether a translation moment was found |
| `translation_sha`, `translation_date` | the translation moment |
| `n_commits` | commits in the document's followed history |
| `lines_head`, `prose_lines_head` | all lines, and prose lines, at HEAD |
| `composition`, `composition_pct` | prose lines at HEAD by tier of last author |
| `baseline_survival_pct` | the `ai-initial` share of the composition |
| `similarity_initial_head` | `difflib` similarity of the initial translation to HEAD, 0 to 1 |
| `commits_by_tier` | commits since translation, by tier |
| `prose_churn_by_tier`, `prose_char_churn_by_tier` | churn since translation, in lines and characters |
| `first_human_touch`, `last_human_touch` | dates of the first and last prose-changing roster commit |
| `days_to_first_human_touch` | from the translation moment |
| `syncs_since_last_human_touch` | machine syncs after the last human touch |
| `review_state` | `machine-only`, `human-touched` or `audit-stale` |
| `human_ids` | roster ids of the people who touched the document; not for publication |
| `source` | with a source checkout and state directory: `source_sha`, `model`, `tool_version` and `pending_commits` (source commits since `source_sha`; `null` when unknown) |

## commits.jsonl

One line per document and commit: a commit that touches three documents has three lines.

| Field | Meaning |
|---|---|
| `document`, `sha`, `date`, `subject` | the commit, as it touched this document |
| `author`, `email` | the commit's author; not for publication |
| `tier` | the tier the rules assigned |
| `adds`, `dels` | all lines added and deleted |
| `prose_adds`, `prose_dels` | prose lines added and deleted |
| `prose_chars_added`, `prose_chars_deleted` | the same in characters |
| `engine_model`, `engine_tool_version` | the engine stamp on a machine commit; `null` otherwise |

This is the file to read when a number looks wrong: filter it by `tier` to see which commits the rules put there.

## pairs.jsonl

One line per before and after line pair, from every commit after the translation moment that is not a machine sync.

| Field | Meaning |
|---|---|
| `document`, `sha`, `date`, `tier` | where the pair comes from |
| `pr` | the pull request number, when the subject carries one |
| `category` | `terminology`, `fluency`, `retranslation`, `addition`, `deletion`, `punctuation-width`, `code-or-markup` or `localise-code-label` |
| `taxonomy` | the broader bucket: `terminology`, `fluency`, `omission`, `style` or `formatting` |
| `similarity` | similarity of the two lines, 0 to 1 |
| `chars_changed` | characters that differ; the whole line for an unpaired addition or deletion |
| `before`, `after` | the two lines; one is empty for an addition or deletion |

## substitutions.csv

Columns `before`, `after`, `count`, `example_before`, `example_after`: a short replacement made inside terminology, fluency and width pairs, how many times it was made across the corpus, and one pair that shows it. Rows are in descending order of count. Expect noise among the single-character rows; the multi-character rows near the top are the glossary candidates.

## overwrites.json

An object keyed by the full SHA of each machine sync that deleted prose.

| Field | Meaning |
|---|---|
| `date`, `subject` | the sync |
| `engine_model`, `engine_tool_version` | the first document's engine stamp, kept for compatibility |
| `documents` | per document: `prose_deleted_by_prior_tier`, `examples`, and that document's own `engine_model` and `engine_tool_version` |

## The review-comment channel

`textstrata collect-pr` writes two further files, separate from the scan.

- `pr_channel.jsonl`, one line per review comment: `pr`, `pr_state`, `comment_id`, `document`, `line`, `author_login`, `roster_id`, `role`, `bot`, `kind` (`comment` or `suggestion`), `created_at`, `body_chars`, `in_reply_to`, and for a suggestion its `before` and `after`. `author_login` and `roster_id` are not for publication.
- `pr_channel.json`, the summary: `repo`, `collected_at`, and counts of `comments`, `suggestions`, `human`, `bot`, `documents`, `by_role` and `pr_states`.
