# Getting started

*Install textstrata, describe one repository, run a scan and read what comes out.*

## Requirements

- Python 3.11 or later, and `git` on the path.
- A local clone of the repository you want to measure, with its full history. A shallow clone hides the history textstrata reads.
- Optionally, a people roster: without one there is no human tier (see [Step 3](#step-3-add-a-roster)).

## Step 1: install

textstrata is not on PyPI yet. Install it from the repository:

```sh
pip install git+https://github.com/QuantEcon/textstrata
textstrata --version
```

To work on textstrata itself, clone it and run `pip install -e ".[dev]"`.

## Step 2: describe the repository

One YAML file per repository. This is a complete configuration for a Chinese translation whose machine commits are signed `[translation-sync]`:

```yaml
name: my-lectures.zh-cn
repo: ../my-lectures.zh-cn       # path to the clone, relative to this file
files: "lectures/*.md"
prose:
  script: Han                    # lines containing this script are prose
baseline:
  strategy: script-jump          # the translation moment is found from content
machine:
  bots: ['\[bot\]']
  sync: ['\[translation-sync\]']
```

Every key, and the defaults, are in [Configuration](configuration.md). The QuantEcon configurations in [`configs/quantecon/`](https://github.com/QuantEcon/textstrata/tree/main/configs/quantecon) are worked examples.

## Step 3: add a roster

textstrata never guesses that a commit is human. A commit counts as `human-editor` or `human-translator` only when its author's e-mail or GitHub handle resolves to a person on the roster; everyone else is `ai-assisted`. A roster is a short YAML file:

```yaml
people:
  - id: a-reviewer
    role: editor
    emails: [12345+a-reviewer@users.noreply.github.com, reviewer@example.org]
```

Point the config at it:

```yaml
people:
  roster: ../team/reviewers.yml
  roles: {editor: human-editor, translator: human-translator}
```

A roster holds e-mail addresses, so keep it in a private place. textstrata records a roster `id` against a commit (`human_ids`), never a display name, and writes no per-person totals.

## Step 4: scan

```sh
textstrata scan my-lectures.yml -o out/my-lectures
```

The scan prints one line per document to standard error, then a one-line JSON summary to standard output:

```text
my-lectures.zh-cn: 50 documents at 0466562
  lectures/about.md: 9 commits, translated 2024-09-27
  lectures/ar1_processes.md: 9 commits, translated 2024-09-30
  ...
prose lines 9214: ai-assisted 6.5%, ai-initial 49.7%, ai-sync 21.6%, human-editor 6.5%, human-translator 15.7%
pairs 4510; recurring substitutions 224; review state {'human-touched': 48}
```

Read the log once. It names anything the scan could not use: a document with no translation moment (`translated None`), an override that matches no commit or more than one, a git call that failed. Each of those is a gap in the numbers that the log makes visible.

`textstrata summary out/my-lectures` prints the corpus totals again from a finished scan.

## Step 5: read the results

A scan writes six files, described field by field in [Artefacts](artefacts.md). Start with these.

| Question | Where to look |
|---|---|
| Whose words does the reader see? | `composition_pct` in `run.json`; per document in `documents.json` |
| How much of the first draft survives? | `baseline_survival_pct` per document |
| Has each document been reviewed, and is the review still current? | `review_state` per document; `human_review_coverage_pct` in `run.json` |
| What do reviewers change? | `pair_categories` in `run.json`; every pair in `pairs.jsonl` |
| Which corrections recur? | `substitutions.csv` |
| What do re-syncs overwrite? | `engine_strata[].overwrote_prose_by_prior_tier` in `run.json`; per sync in `overwrites.json` |

### A worked reading

The reference run is QuantEcon's `lecture-intro.zh-cn` at commit `0466562`, scanned with the project roster.

- **Composition.** Of 9,214 prose lines, 49.7% are still the machine's first draft as it landed, 21.6% came from later machine re-syncs, 22.2% were last written by a translator or an editor, and 6.5% by disclosed AI assistance or unresolved authors.
- **Review state.** All 48 translated documents are `human-touched`. None is `audit-stale`: no document has had three re-syncs since its last human edit. The median time from translation to first human touch is 16 days.
- **Edit categories.** Of 4,510 pairs, terminology (1,380) and fluency (1,233) dominate, and almost all of both are human.
- **Overwrites.** Re-syncs deleted 1,336 prose lines. 927 of them, 69%, had last been written by a person.
- **Recurring substitutions.** 224 short replacements recur. The most frequent, 代理 to 个体, was made 20 times by hand: a candidate for the engine's glossary.

Two cautions apply to every reading. Line blame credits a whole line to whoever last changed one character of it, so human shares by line are an upper bound; churn in characters is the tighter measure. And a squash merge hides human work done inside a machine-drafted pull request, so `ai-initial` means *as landed*. [Method](method.md#known-limits) lists every limit.

## When the rules get a commit wrong

Classification is by rule. When a rule misreads a commit, correct it with data, not code:

- **A commit in the wrong tier**: add it to the per-commit overrides file with a note ([Configuration](configuration.md#per-commit-overrides)).
- **A document whose translation moment is wrong**, such as one with a discarded first draft: name the right commit in `baseline.overrides`.
- **A reviewer showing as `ai-assisted`**: their e-mail or handle is not on the roster. List unresolved authors from `commits.jsonl` and add the ones who belong.

## Reproducing a run

The same checkout and config give the same artefacts. `run.json` records what the run depended on: the scanned commit, the hash of the config, roster and overrides files, and the git version. Only `scanned_at` changes between two runs of the same inputs.

## The review-comment channel

Squash merges and closed pull requests carry review that no commit records. `textstrata collect-pr CONFIG` reads review comments and suggestions through the GitHub API into `pr_channel.jsonl`. It is the only command that touches the network, it needs an authenticated `gh`, and it is separate from the scan.
