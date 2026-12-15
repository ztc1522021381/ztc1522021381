"""随包问法评测集：逐条读取 tests/eval/questions.json，每条一个新会话，在无密钥的规则模式下核对意图、结果与关键文字。

每项字段：as 身份、q 问题、intent 期望意图、outcome 期望结果类型、code 期望代码（不写表示不应带代码）、
contains 回答正文里必须出现的文字或数字、not_contains 回答正文、卡片、引用、提示里都不得出现的文字。
期望值里的数字来自对运行库的直接查询和 DELIVERY.md 第 1 节的基准数表，不是抄程序的输出；
用例不通过时先查程序，不要改期望值去迁就。
"""
import json
from pathlib import Path

import pytest

from helpers import chat, dumps

CASES = json.loads((Path(__file__).parent / "eval" / "questions.json").read_text(encoding="utf-8"))
FIELDS = {"as", "q", "intent", "outcome", "code", "contains", "not_contains"}


def test_eval_set_is_well_formed():
    assert len(CASES) >= 45
    for case in CASES:
        assert {"as", "q", "intent", "outcome"} <= set(case) <= FIELDS, case
        assert case["as"] in ("line_a", "line_b", "supervisor", "manager"), case
    assert len({(c["as"], c["q"]) for c in CASES}) == len(CASES), "同一身份下的问题不应重复"


@pytest.mark.parametrize("case", CASES, ids=[f"{i + 1:02d}-{c['as']}" for i, c in enumerate(CASES)])
def test_eval_question(client, case):
    d = chat(client(case["as"]), case["q"])
    assert d["mode"] == "fallback", "评测在无密钥的规则模式下进行"
    assert (d["intent"], d["outcome"], d.get("code")) == (case["intent"], case["outcome"], case.get("code")), d["reply"]
    for text in case.get("contains", []):
        assert text in d["reply"], (text, d["reply"])
    shown = dumps({k: d[k] for k in ("reply", "cards", "citations", "notices", "data_scope", "pending_action")})
    for text in case.get("not_contains", []):
        assert text not in shown, (text, shown)
