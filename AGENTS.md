# AGENTS.md — working in this repository

- `textstrata` is a **general** tool with QuantEcon as its reference configuration. Anything repository- or program-specific belongs in `configs/`, never in `src/`.
- Determinism is a contract: the same checkout and config must produce the same artefacts. No network, no model calls, no timestamps inside metrics (only `run.json`'s `scanned_at`).
- Classification is by **rule**, in the documented precedence (`docs/method.md`). Do not add author-name heuristics; identity resolves by e-mail and handle only. A commit the rules get wrong goes in an overrides file with a note, not in code.
- Change the method only with the regression test green (`tests/test_regression.py`, needs `TEXTSTRATA_INTRO_ZH_CN_REPO`), or with the fixture and `docs/method.md` updated in the same change and the departure explained.
- Published metrics are by tier and category. Per-person fields (`human_ids`) exist for project management; do not add per-person aggregates to `run.json`.
- Australian English in prose; `ruff check` and `pytest` before every commit.

## Code of AI Use

> [!IMPORTANT]
> **QuantEcon's Code of AI Use**
> ([QEP-5](https://github.com/QuantEcon/qeps/blob/main/qeps/qep-0005-code-of-ai-use.md)).
> AI-assisted contributions are welcome. In exchange:
>
> 1. **A human is in the loop.** Choose the task, read the result before asking
>    anyone else to, submit it under your own account, and answer review on it
>    yourself.
> 2. **Disclose.** Put one line in the pull-request description or a commit
>    message: `Assisted-by: <tool> (<model>)` where AI tools meaningfully
>    contributed to the code, tests, or text, or `Assisted-by: none` where they
>    did not.
> 3. **Own it.** Be able to explain the change and answer review on it: read
>    every line, or read the tests that would fail if it were wrong.
> 4. **Verify before you claim.** Say tests pass, coverage rose, or benchmarks
>    improved only if you ran them to completion.
> 5. **Don't crawl, duplicate, or farm.** No automation that crawls our issue
>    tracker; check for an existing pull request before starting; never
>    mass-submit; and do not use AI tools on issues labelled `good first issue`.
> 6. **Put it right.** If a maintainer points at a lapse, amend the pull
>    request, or carry the point into your next one.
>
> This covers anything you ask a maintainer to read: pull requests, issues,
> review comments, and proposals.
