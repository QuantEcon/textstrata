import pytest

from textstrata.config import Config, ConfigError, ProseConfig, load_config
from textstrata.git import Commit, iso_date, parse_trailers
from textstrata.pairs import categorise, changed_chars, fenced_lines, line_pairs, parse_hunks
from textstrata.prose import Prose
from textstrata.roster import Person, Roster
from textstrata.tiers import TierContext

# the QuantEcon reference configuration's code-line patterns
QE_CODE = [r"^\s*(import |from |def |class )", r"^\s*(plt\.|ax\.|fig|np\.|pd\.)", r"^\s*[@#]",
           r"^\s*`{3}", r"^\s*(\}\}|\{\{)", r"[=\[\]]"]


def prose_han(code_patterns=None):
    return Prose(ProseConfig(script="Han", punctuation_map={",": "，", ".": "。"},
                             code_patterns=QE_CODE if code_patterns is None else code_patterns))


def test_prose_ratio_and_lines():
    p = prose_han()
    assert p.ratio("import numpy as np") == 0.0
    assert p.ratio("我们求解均衡") == 1.0
    assert p.is_prose("x = 1  # 注释") and not p.is_prose("x = 1")
    assert p.is_translated("这是一段中文文字\n\n```python\nx=1\n```\n")
    assert not p.is_translated("```python\nimport numpy as np\nnp.zeros(3)\n```\nhello")


def test_categorise():
    p = prose_han()
    assert categorise("这些代理人都居住在一个单位正方形上。", "这些个体都居住在一个单位正方形上。", p)[0] == "terminology"
    assert categorise("首先解释增长事实是主要目的.", "首先解释增长事实是主要目的。", p)[0] == "punctuation-width"
    # a short replacement in an otherwise unchanged line is word choice by the string
    # rule, even when it turns a localised code label back into English
    assert categorise("路径 = np.empty((4, length))", "paths = np.empty((4, length))", p)[0] == "terminology"
    assert categorise("x = 1", "x = 2", p)[0] == "code-or-markup"
    assert categorise("ax.set_xlabel('time')", "ax.set_xlabel('时间')", p)[0] == "localise-code-label"
    assert categorise("完全不同的一句话，没有任何重叠。", "这里讨论价格水平如何决定。", p)[0] == "retranslation"


def test_changed_chars():
    # a one-character punctuation fix counts one character each way, not the line
    assert changed_chars("首先解释增长事实是主要目的.", "首先解释增长事实是主要目的。") == (1, 1)
    assert changed_chars("这些代理人都居住。", "这些个体都居住。") == (3, 2)
    assert changed_chars("一样的行。", "一样的行。") == (0, 0)
    assert changed_chars("", "新增的一行。") == (0, 6)


def test_hunks_and_pairs():
    diff = "@@ -10,2 +10,2 @@\n-旧的第一行。\n-旧的第二行。\n+新的第一行。\n+新的第二行。\n@@ -20 +20,0 @@\n-被删除的一行。\n"
    hunks = parse_hunks(diff)
    assert [h.ostart for h in hunks] == [10, 20]
    pairs, _adds, _dels = line_pairs(hunks[0], prose_han())
    assert len(pairs) == 2 and pairs[0][0] == 10
    _, _, dels = line_pairs(hunks[1], prose_han())
    assert dels == [(20, "被删除的一行。")]


def test_trailers():
    t = parse_trailers("Body\n\nCo-authored-by: Example Editor <12345+ExampleEditor@users.noreply.github.com>\nAI-Assisted: Claude\n")
    assert t["co-authored-by"] and t["ai-assisted"] == ["Claude"]
    # an empty trailer value does not swallow the next trailer
    for empty in ("Reviewed-by: \n", "Reviewed-by:\n"):
        t = parse_trailers(empty + "Assisted-by: Claude Code\n")
        assert t == {"reviewed-by": [""], "assisted-by": ["Claude Code"]}


def make_ctx(tmp_path, overrides=None):
    (tmp_path / ".git").mkdir()
    cfg = Config(name="t", repo=tmp_path, base_dir=tmp_path)
    cfg.machine.sync = [r"\[translation-sync\]", "resync"]
    roster = Roster()
    ed = Person(id="ed", role="editor", emails=["ed@example.org"])
    tr = Person(id="tr", role="translator", emails=["tr@example.org"])
    for p in (ed, tr):
        roster.people.append(p)
        roster.by_handle[p.id] = p
        for e in p.emails:
            roster.by_email[e] = p
    return TierContext(cfg, roster, overrides or {})


def c(sha, author="Someone", email="x@example.org", subject="update", trailers=None):
    k = Commit(sha=sha, author=author, email=email, date="2025-01-01T00:00:00+00:00", subject=subject)
    k.trailers = trailers or {}
    return k


def test_tier_precedence(tmp_path):
    ctx = make_ctx(tmp_path, {"ccc": "human-translator"})
    T = "aaa" * 13 + "a"
    # 1. machine beats everything, even a roster author
    assert ctx.classify(c("1" * 40, "Example", "ed@example.org", "🌐 [translation-sync] x"), T, False) == "ai-sync"
    assert ctx.classify(c("2" * 40, "dependabot[bot]", "d@bots"), T, False) == "ai-sync"
    # 2. the translation moment is AI regardless of committer
    assert ctx.classify(c(T, "Translator", "tr@example.org", "[solow] Translation"), T, False) == "ai-initial"
    # ...and outranks the machine rule: a sync-signed or bot-authored first draft is
    # ai-initial (#18 option A); the same signature on any other commit stays ai-sync
    assert ctx.classify(c(T, "Engine", "e@example.org", "[translation-sync] solow"), T, False) == "ai-initial"
    assert ctx.classify(c(T, "translator[bot]", "b@bots", "solow"), T, False) == "ai-initial"
    assert ctx.classify(c("b" * 40, "Engine", "e@example.org", "[translation-sync] solow"), T, False) == "ai-sync"
    # overrides apply after 1–2 and before the author rules
    assert ctx.classify(c("ccc" + "0" * 37, "mmcky", "m@example.org"), T, False) == "human-translator"
    # 3. disclosure
    assert ctx.classify(c("3" * 40, "copilot-swe-agent[bot]", "c@bots", trailers={"co-authored-by": ["ed <ed@example.org>"]}), T, False) == "ai-assisted"
    assert ctx.classify(c("4" * 40, "ed", "ed@example.org", trailers={"ai-assisted": ["Claude"]}), T, False) == "ai-assisted"
    # 4–5. roster roles, including the co-author transcription path
    assert ctx.classify(c("5" * 40, "Ed", "ed@example.org"), T, False) == "human-editor"
    assert ctx.classify(c("6" * 40, "Tr", "tr@example.org"), T, False) == "human-translator"
    assert ctx.classify(c("7" * 40, "mmcky", "m@example.org", trailers={"co-authored-by": ["Tr <tr@example.org>"]}), T, False) == "human-translator"
    # 6. seed, 7. default-deny
    assert ctx.classify(c("8" * 40, "mmcky", "m@example.org"), T, True) == "seed"
    assert ctx.classify(c("9" * 40, "mmcky", "m@example.org"), T, False) == "ai-assisted"


def test_noreply_handle_resolution():
    r = Roster()
    p = Person(id="ExampleEditor", role="editor")
    r.by_handle["exampleeditor"] = p
    assert r.resolve_email("12345+ExampleEditor@users.noreply.github.com") is p


def test_baseline_strategy_validated(tmp_path):
    (tmp_path / ".git").mkdir()
    # state-file without a state directory, and unknown strategies, fail loudly
    for strategy, msg in (("state-file", "requires machine.state_dir"), ("bogus", "must be script-jump")):
        p = tmp_path / f"{strategy}.yml"
        p.write_text(f"name: t\nrepo: {tmp_path}\nbaseline: {{strategy: {strategy}}}\n", encoding="utf-8")
        with pytest.raises(ConfigError, match=msg):
            load_config(p)
    p = tmp_path / "ok.yml"
    p.write_text(f"name: t\nrepo: {tmp_path}\nbaseline: {{strategy: state-file}}\n"
                 "machine: {state_dir: .translate/state}\n", encoding="utf-8")
    assert load_config(p).baseline.strategy == "state-file"


def test_headings_and_links_are_prose_edits():
    p = prose_han()
    # a translated heading is a prose edit, not a localised code label
    assert categorise("## Overview", "## 概述", p)[0] not in ("localise-code-label", "code-or-markup")
    assert categorise("### Exercises", "### 练习", p)[0] not in ("localise-code-label", "code-or-markup")
    # a sentence with a markdown link (brackets, `=` in the URL) likewise
    assert categorise("See [the docs](https://example.org/?a=1) for more.", "参见[文档](https://example.org/?a=1)。",
                      p)[0] not in ("localise-code-label", "code-or-markup")
    # code-like lines are still localised code labels: a code comment (`# ` at level 1
    # is read as a comment), indexing and assignment outside a link
    assert categorise("# Update wealth", "# 更新财富", p)[0] == "localise-code-label"
    assert categorise("    # Update wealth", "    # 更新财富", p)[0] == "localise-code-label"
    # an indented `## ` line is a code comment, not a heading (CommonMark allows 0-3 spaces)
    assert categorise("    ## Draw the plot", "    ## 画图", p)[0] == "localise-code-label"
    assert categorise("\t## helper", "\t## 辅助函数", p)[0] == "localise-code-label"
    assert categorise("   ## Overview", "   ## 概述", p)[0] != "localise-code-label"
    # an indexed call is not a link: its brackets still mark code
    assert categorise("results[k](t)", "results[k](t)  # 计算", p)[0] == "localise-code-label"
    assert categorise("See ![plot](fig.png) below.", "见下图![图](fig.png)。", p)[0] != "localise-code-label"
    assert categorise("label = 'x[0] wealth'", "label = 'x[0] 财富'", p)[0] == "localise-code-label"
    assert categorise("ax.set_title('[a](b)')", "ax.set_title('[甲](b)')", p)[0] == "localise-code-label"


def test_fenced_lines():
    lines = [
        "## Overview",            # 1
        "```{code-cell} ipython3",  # 2 opener (an info string is allowed)
        "## Draw the plot",       # 3 inside
        "~~~",                    # 4 inside: a tilde line does not close a backtick fence
        "``` x",                  # 5 inside: a closer takes no info string
        "```",                    # 6 closer
        "## Exercises",           # 7
        "   ````",                # 8 opener, three spaces in
        "```",                    # 9 inside: shorter than the opener
        "## inner",               # 10 inside
        "`````  ",                # 11 closer: longer, trailing spaces allowed
        "    ```",                # 12 four spaces in: not a fence
        "## after",               # 13
        "~~~ `ok`",               # 14 opener: a tilde info string may hold backticks
        "## unterminated",        # 15 inside to the end
        "x = 1",                  # 16
    ]
    assert fenced_lines("\n".join(lines)) == {3, 4, 5, 9, 10, 15, 16}
    assert fenced_lines("``` a`b\n## not code\n") == frozenset()  # a backtick info string may not hold `
    assert fenced_lines("") == frozenset()
    # lines are counted on `\n` only, as git counts them: a U+2028 or form feed inside a
    # line does not shift the numbers, and a CRLF file reads like an LF one
    for odd in ("\u2028", "\x0c", "\x85"):
        assert fenced_lines(f"甲{odd}乙\n```\n## c\n```\n## h\n") == {3}
    assert fenced_lines("```\r\n## c\r\n```\r\n## h\r\n") == {2}


def test_fenced_lines_in_list_items():
    # an opener right after a list marker opens a block in that item; its closer sits at
    # the item's content indent, and a heading after the block is still outside
    doc = "# 讲座丁\n\n这是机器翻译的第一稿。\n\n- ```python\n  x = 1\n  ```\n\n## Exercises\n\n这是练习。\n"
    assert fenced_lines(doc) == {6}
    assert categorise("## Exercises", "## 练习", prose_han(), in_fence=9 in fenced_lines(doc))[0] \
        != "localise-code-label"
    for marker in ("*", "+", "1.", "12)"):
        pad = " " * (len(marker) + 1)
        assert fenced_lines(f"{marker} ~~~\n{pad}## c\n{pad}~~~\n## h\n") == {2}, marker
    # a closer counts its up-to-three spaces from the content indent: four more is content
    assert fenced_lines("1. ```\n   a\n       ```\n      ```\n## h\n") == {2, 3}
    # a non-blank line indented less than the item ends the item and its block; a blank
    # line does not
    assert fenced_lines("- ```\n  a\n\n  b\n## h\n") == {2, 3, 4}
    assert fenced_lines("- ```\n  a\n```\n## in\n```\n## out\n") == {2, 4}
    # a fence opened on its own line inside an item, up to three spaces in
    assert fenced_lines("- 第一步：\n  ```python\n  ## c\n  ```\n## h\n") == {3}
    # not a list marker: no space after it, or two markers
    assert fenced_lines("-```\n## h\n") == frozenset()
    assert fenced_lines("- - ```\n## h\n") == frozenset()


def test_fenced_lines_tabs_and_items():
    # a tab is expanded to a four-column stop: a tab-indented code line stays inside the
    # item's block, and the two-space closer closes it
    assert fenced_lines("- ```python\n\tpass\n  ```\n## Heading\n") == {2}
    # a fence opened on its own line in an item takes the item's content indent: a closer
    # up to three spaces further in closes it, and a dedent ends an unclosed one
    assert fenced_lines("- item\n\n  ```\n  ## x\n    ```\n## Heading\n") == {4}
    assert fenced_lines("- item\n\n  ```\n  ## x\n## Heading\n") == {4}
    assert fenced_lines("1. item\n\n    ~~~\n   ## x\n## Heading\n") == {4}
    # nested items: the innermost open item's indent counts, and a dedent closes items
    assert fenced_lines("- a\n  - b\n\n       ```\n    c\n  ```\n## h\n") == {5}
    # a line indented less than the item ends it: the next fence is at the top level
    assert fenced_lines("- a\n\nprose\n  ```\n## in\n```\n## out\n") == {5}
    # a top-level fence is unchanged by an item before it
    assert fenced_lines("- a\n\n```\n## c\n```\n## h\n") == {4}


def test_heading_inside_fence_is_code():
    p = prose_han()
    # inside a fence a `## ` line is a comment, at any indentation
    assert categorise("## Draw the plot", "## 画图", p, in_fence=True)[0] == "localise-code-label"
    assert categorise("  ## Draw the plot", "  ## 画图", p, in_fence=True)[0] == "localise-code-label"
    assert categorise("    ## Draw the plot", "    ## 画图", p, in_fence=True)[0] == "localise-code-label"
    # outside (and by default) it is still a heading
    assert categorise("## Draw the plot", "## 画图", p, in_fence=False)[0] != "localise-code-label"
    assert categorise("## Draw the plot", "## 画图", p)[0] != "localise-code-label"
    # only the heading exemption is lifted: the patterns still decide, and prose stays prose
    unset = prose_han(ProseConfig().code_patterns)
    assert categorise("## Draw the plot", "## 画图", unset, in_fence=True)[0] != "localise-code-label"
    assert categorise("这些代理人都居住。", "这些个体都居住。", p, in_fence=True)[0] == "terminology"


def test_code_patterns_from_config(tmp_path):
    from pathlib import Path

    import yaml
    # the QuantEcon configs carry the reference list
    root = Path(__file__).resolve().parent.parent / "configs" / "quantecon"
    for name in ("intro-zh-cn.yml", "python-zh-cn.yml", "programming-zh-cn.yml"):
        assert yaml.safe_load((root / name).read_text(encoding="utf-8"))["prose"]["code_patterns"] == QE_CODE
    # the default is empty: with no patterns configured, no line is a code label
    assert ProseConfig().code_patterns == []
    unset = prose_han(ProseConfig().code_patterns)
    for old, new in (("ax.set_xlabel('time')", "ax.set_xlabel('时间')"), ("# Update wealth", "# 更新财富"),
                     ("label = 'wealth'", "label = '财富'"), ("## Overview", "## 概述")):
        assert categorise(old, new, unset)[0] != "localise-code-label"
    # a configured pattern brings the category back
    assert categorise("label = 'wealth'", "label = '财富'", prose_han(["="]))[0] == "localise-code-label"
    # validated at load
    (tmp_path / ".git").mkdir()
    p = tmp_path / "c.yml"
    p.write_text(f"name: t\nrepo: {tmp_path}\nprose: {{code_patterns: ['(bad']}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="bad regex"):
        load_config(p)
    p.write_text(f"name: t\nrepo: {tmp_path}\nprose: {{code_patterns: 'np\\.'}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="list of regex strings"):
        load_config(p)
    # the key with every entry commented out means no patterns
    p.write_text(f"name: t\nrepo: {tmp_path}\nprose:\n  code_patterns:\n  #  - 'np\\.'\n", encoding="utf-8")
    assert load_config(p).prose.code_patterns == []


def test_link_masking_edge_cases():
    p = prose_han()
    # a destination with balanced parentheses is consumed whole, leaving no `?lang=en)` tail
    assert categorise("See [the guide](https://example.org/Guide_(v2)?lang=en).",
                      "参见[指南](https://example.org/Guide_(v2)?lang=en)。", p)[0] != "localise-code-label"
    assert categorise(r"See [it](https://example.org/a\)b=1).", r"见[此](https://example.org/a\)b=1)。",
                      p)[0] != "localise-code-label"
    # indexing after a non-ASCII identifier is not a link
    assert categorise("α[k](t)", "α[k](t)  # 计算", p)[0] == "localise-code-label"
    # a masked leading link does not expose the next word to anchored patterns
    assert categorise("[Download](https://example.org/file) from the project page.",
                      "从项目页面[下载](https://example.org/file)。", p)[0] != "localise-code-label"
    # link-shaped text inside a string literal in code is string content, not a link
    assert categorise("print('[a](b)')", "print('[甲](b)')", p)[0] == "localise-code-label"
    assert categorise('print(f"[x](y)")', 'print(f"[甲](y)")', p)[0] == "localise-code-label"


def test_ai_disclosure_precedence(tmp_path):
    ctx = make_ctx(tmp_path)
    ctx.cfg.disclosure.trailers = ["AI-Assisted", "Assisted-by"]
    ctx.cfg.disclosure.coauthors = [r"^noreply@anthropic\.com$"]
    ctx = TierContext(ctx.cfg, ctx.roster, {})
    T = "f" * 40
    ai = "Claude <noreply@anthropic.com>"
    # an AI co-author on a roster author's commit: rule 3 outranks rules 4–5
    assert ctx.classify(c("1" * 40, "Ed", "ed@example.org", trailers={"co-authored-by": [ai]}), T, False) == "ai-assisted"
    # matched on the address, never the display name
    assert ctx.classify(c("2" * 40, "Ed", "ed@example.org",
                          trailers={"co-authored-by": ["noreply@anthropic.com <tr@example.org>"]}), T, False) == "human-editor"
    # Assisted-by: <tool> discloses; Assisted-by: none (any case) does not
    assert ctx.classify(c("3" * 40, "Ed", "ed@example.org", trailers={"assisted-by": ["Claude Code"]}), T, False) == "ai-assisted"
    assert ctx.classify(c("4" * 40, "Ed", "ed@example.org", trailers={"assisted-by": ["None"]}), T, False) == "human-editor"
    assert ctx.classify(c("5" * 40, "Tr", "tr@example.org", trailers={"assisted-by": ["none"]}), T, False) == "human-translator"
    # a roster co-author still credits a non-roster commit, and is the credited person
    k = c("6" * 40, "mmcky", "m@example.org", trailers={"co-authored-by": ["Tr <tr@example.org>"]})
    assert ctx.classify(k, T, False) == "human-translator"
    assert ctx.credited_person(k).id == "tr"


def test_disclosure_lists_validated(tmp_path):
    (tmp_path / ".git").mkdir()
    p = tmp_path / "c.yml"
    p.write_text(f"name: t\nrepo: {tmp_path}\ndisclosure: {{coauthors: ['(unclosed']}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="bad regex"):
        load_config(p)
    p.write_text(f"name: t\nrepo: {tmp_path}\ndisclosure: {{coauthors: noreply}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="list of strings"):
        load_config(p)


def test_trailer_address():
    from textstrata.roster import trailer_address
    assert trailer_address("Claude <noreply@anthropic.com>") == ("email", "noreply@anthropic.com")
    # the address is found wherever it sits, the display name is never returned
    assert trailer_address("Claude Code Bot <noreply@anthropic.com> (via web)") == ("email", "noreply@anthropic.com")
    assert trailer_address("@ExampleEditor") == ("handle", "ExampleEditor")
    assert trailer_address("Claude Code Bot") == ("none", "")
    ctx_cfg = Config(name="t", repo=None, base_dir=None)  # type: ignore[arg-type]
    ctx_cfg.disclosure.coauthors = [r"noreply@anthropic\.com", "Claude"]
    ctx = TierContext(ctx_cfg, Roster())
    assert ctx.is_ai_coauthor("Claude Code Bot <noreply@anthropic.com> (via web)")
    # an unanchored pattern is still never matched against a display name
    assert not ctx.is_ai_coauthor("Claude Code Bot <someone@example.org>")
    assert not ctx.is_ai_coauthor("Claude Code Bot")


def test_sha_overrides_validated(tmp_path):
    from textstrata.config import load_overrides
    (tmp_path / ".git").mkdir()

    def cfg_with(baseline_sha):
        p = tmp_path / "c.yml"
        p.write_text(f"name: t\nrepo: {tmp_path}\nbaseline:\n  overrides:\n"
                     f"    lectures/a.md: {baseline_sha}\noverrides: ov.yml\n", encoding="utf-8")
        return p

    # an all-digit baseline value: unquoted it is a number (an error), quoted it is fine
    with pytest.raises(ConfigError, match="read by YAML as a number; quote it"):
        load_config(cfg_with("1234567"))
    assert load_config(cfg_with("'1234567'")).baseline.overrides == {"lectures/a.md": "1234567"}
    for bad, msg in (("abc12", "7 to 40 hex"), ("'cd9808g'", "7 to 40 hex")):
        with pytest.raises(ConfigError, match=msg):
            load_config(cfg_with(bad))
    cfg = load_config(cfg_with("CD9808C"))
    assert cfg.baseline.overrides == {"lectures/a.md": "cd9808c"}
    # per-commit keys: unquoted 0123456 is YAML's octal 42798
    ov = tmp_path / "ov.yml"
    ov.write_text("overrides:\n  0123456: seed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="42798 was read by YAML as a number; quote it"):
        load_overrides(cfg)
    ov.write_text("overrides:\n  '0123456': seed\n  8b97f8a: {tier: seed, note: x}\n", encoding="utf-8")
    assert load_overrides(cfg) == {"0123456": "seed", "8b97f8a": "seed"}
    ov.write_text("overrides:\n  8b97f8: seed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="7 to 40 hex"):
        load_overrides(cfg)


def test_override_report(tmp_path):
    ctx = make_ctx(tmp_path, {"abcdef1": "seed", "1234567": "seed", "fedcba9": "seed", "7777777": "seed"})
    T = "f" * 40
    # one commit in two documents' histories is one match
    for _ in range(2):
        ctx.classify(c("abcdef1" + "0" * 33), T, False)
    # two distinct commits behind one prefix: reported, and the override decides neither,
    # whichever is classified first
    ctx.know_commits(["1234567" + "0" * 33, "1234567" + "1" * 33])
    assert ctx.classify(c("1234567" + "0" * 33), T, False) != "seed"
    assert ctx.classify(c("1234567" + "1" * 33), T, False) != "seed"
    # an override on a machine commit cannot apply
    ctx.classify(c("fedcba9" + "0" * 33, subject="[translation-sync] x"), T, False)
    report = ctx.override_report()
    assert not any("abcdef1" in ln for ln in report)
    assert any(ln.startswith("override 1234567 matches 2 commits") and "is ignored" in ln for ln in report)
    assert ctx.classify(c("abcdef1" + "0" * 33), T, False) == "seed"  # an unambiguous one still applies
    assert any(ln.startswith("override fedcba9 not applied") and "ai-sync" in ln for ln in report)
    assert "override 7777777 matches no commit in the scanned histories" in report


def test_overrides_file_shapes(tmp_path):
    from textstrata.config import load_overrides
    (tmp_path / ".git").mkdir()
    p = tmp_path / "c.yml"
    p.write_text(f"name: t\nrepo: {tmp_path}\noverrides: ov.yml\n", encoding="utf-8")
    cfg = load_config(p)
    ov = tmp_path / "ov.yml"
    # every entry commented out: no overrides, not a crash
    ov.write_text("overrides:\n  # 8b97f8a: seed\n", encoding="utf-8")
    assert load_overrides(cfg) == {}
    ov.write_text("", encoding="utf-8")
    assert load_overrides(cfg) == {}
    ov.write_text("overrides: [8b97f8a]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="must be a mapping"):
        load_overrides(cfg)
    # malformed but falsy values are errors too, not a silently empty overrides file
    for text in ("overrides: []\n", "overrides: false\n", "overrides: 0\n", "[]\n", "false\n", "0\n"):
        ov.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError, match="must be a mapping"):
            load_overrides(cfg)
    # nested prefixes would match one commit and only one could apply
    ov.write_text("overrides:\n  fbe627f: seed\n  fbe627f72: human-editor\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="fbe627f is a prefix of override fbe627f72"):
        load_overrides(cfg)


def test_iso_date_normalises_utc():
    from datetime import datetime
    # newer git writes `Z`, older `+00:00`: artefacts always carry `+00:00`
    assert iso_date("2026-01-01T00:00:00Z") == "2026-01-01T00:00:00+00:00"
    assert iso_date("2026-01-01T00:00:00+00:00") == "2026-01-01T00:00:00+00:00"
    assert iso_date("2026-08-04T19:51:17+10:00") == "2026-08-04T19:51:17+10:00"
    assert datetime.fromisoformat(iso_date("2026-01-01T00:00:00Z")) == datetime.fromisoformat("2026-01-01T00:00:00+00:00")
