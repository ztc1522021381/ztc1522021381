"""三模式：真实模型路径（上游用假响应替身）、错密钥、超时降级；每轮上游调用不超过 2 次。"""
import json

import httpx
import pytest

from helpers import chat, data

FAKE_KEY = "sk-test-not-a-real-key-0001"


class _Resp:
    def __init__(self, status, text=""):
        self.status_code = status
        self._text = text

    def json(self):
        return {"choices": [{"message": {"content": self._text}}], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}


@pytest.fixture
def live(monkeypatch):
    from app import llm
    llm.reset_state()
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    calls = []

    def install(handler):
        def fake_post(url, **kwargs):
            calls.append({"url": url, "json": kwargs.get("json"), "headers": kwargs.get("headers")})
            return handler(kwargs.get("json"))
        monkeypatch.setattr(httpx, "post", fake_post)
        return calls
    yield install
    llm.reset_state()


def _mode(c):
    return data(c.get("/api/health"))["model"]


def test_live_rule_hit_uses_at_most_two_calls(client, live):
    calls = live(lambda body: _Resp(200, "11 月月报计划完成率为 96.32%，按完工总量除以计划总量计算。"))
    sup = client("supervisor")
    assert _mode(sup)["mode"] == "live" and _mode(sup)["configured"] is True
    d = chat(sup, "11 月月报里的计划完成率怎么算？")
    assert d["outcome"] == "answered" and d["mode"] == "live"
    assert d["trace"]["llm_calls"] <= 2 and len(calls) <= 2
    assert calls and calls[0]["url"].endswith("/chat/completions")
    assert d["trace"]["tokens"]["prompt"] >= 11
    # 用户原文只出现在带定界标记的用户消息里，系统提示词不含业务数据
    for call in calls:
        msgs = call["json"]["messages"]
        assert msgs[0]["role"] == "system" and "26867" not in msgs[0]["content"]
        assert "USER_TEXT" in msgs[-1]["content"]
    assert FAKE_KEY not in json.dumps(d, ensure_ascii=False)


def test_number_guard_discards_invented_numbers(client, live):
    live(lambda body: _Resp(200, "计划完成率是 12345.67%，一共 999999 件。"))
    sup = client("supervisor")
    d = chat(sup, "11 月月报里的计划完成率怎么算？")
    assert "999999" not in d["reply"] and "12345.67" not in d["reply"]
    assert "96.32%" in d["reply"]
    gen = [s for s in d["trace"]["steps"] if s["key"] == "generate"][0]
    assert gen["status"] == "fallback"


def test_unknown_intent_falls_back_to_model_once(client, live):
    calls = live(lambda body: _Resp(200, "help"))
    a = client("line_a")
    d = chat(a, "今天天气真不错呀朋友")
    assert d["outcome"] in ("answered", "insufficient")
    assert d["trace"]["llm_calls"] <= 2 and len(calls) <= 2
    # 模型输入只有用户原文与工具清单，不含任何日报数据
    assert "WX-A-" not in json.dumps(calls[0]["json"], ensure_ascii=False)


def test_bad_key_degrades_to_fallback(client, live):
    live(lambda body: _Resp(401))
    sup = client("supervisor")
    d = chat(sup, "11 月月报里的计划完成率怎么算？")
    assert d["outcome"] == "answered" and "96.32%" in d["reply"]
    m = _mode(sup)
    assert m["mode"] == "fallback" and m["reason"] == "BAD_KEY"
    assert FAKE_KEY not in json.dumps(m, ensure_ascii=False)
    d2 = chat(sup, "哪一条线还有日报没通过审核？")
    assert d2["mode"] == "fallback" and d2["trace"]["llm_calls"] == 0


def test_timeout_degrades_to_fallback(client, live):
    def boom(body):
        raise httpx.TimeoutException("timeout")
    live(boom)
    sup = client("supervisor")
    d = chat(sup, "11 月月报里的计划完成率怎么算？")
    assert d["outcome"] == "answered" and "26867" in d["reply"]
    assert _mode(sup)["reason"] == "TIMEOUT"


def test_forced_mock_never_calls_upstream(client, live, monkeypatch):
    calls = live(lambda body: _Resp(200, "不应被调用"))
    monkeypatch.setenv("WX_FORCE_MOCK", "1")
    sup = client("supervisor")
    assert _mode(sup)["mode"] == "mock" and _mode(sup)["reason"] == "FORCED_MOCK"
    d = chat(sup, "看 11 月 30 日到 12 月 6 日的周报")
    assert d["mode"] == "mock" and calls == []
    assert "4865" in json.dumps(d, ensure_ascii=False)


def test_phrase_switch_off_keeps_business_data_local(client, live, monkeypatch):
    """WX_LLM_PHRASE=0：模型只做意图兜底，发出去的只有用户原话和工具清单，报表数字与条款原文不出本机。"""
    calls = live(lambda body: _Resp(200, '{"intent": "unknown"}'))
    monkeypatch.setenv("WX_LLM_PHRASE", "0")
    sup = client("supervisor")
    assert _mode(sup)["mode"] == "live"
    asked = [("看 11 月 30 日到 12 月 6 日的周报", ["4865", "4719", "97.00%", "完工比计划少 146 件"]),
             ("11 月月报里的计划完成率怎么算？", ["26867 ÷ 27894", "96.32%"]),
             ("12 月 3 日 A 线日报审核了吗", ["WX-A-20261203", "644"]),
             ("主管审核留档规范有什么要求？", ["KN-04", "审签留痕"])]
    for q, expects in asked:
        d = chat(sup, q)
        assert d["outcome"] == "answered" and d["mode"] == "live", q
        assert all(x in d["reply"] for x in expects), (q, d["reply"])
        assert d["trace"]["llm_calls"] == 0
        gen = [s for s in d["trace"]["steps"] if s["key"] == "generate"][0]
        assert gen["status"] == "ok" and gen["mode"] != "live" and "不向模型发送业务数据" in gen["summary"]
    assert calls == [], "规则能认出的问题不应有任何上游请求"
    # 规则认不出的话仍交给模型判断意图：只带用户原话和工具清单
    d = chat(sup, "那个东西弄一下吧")
    assert d["outcome"] == "insufficient" and len(calls) == 1
    sent = json.dumps([c["json"] for c in calls], ensure_ascii=False)
    assert "那个东西弄一下吧" in sent and "意图清单" in sent
    assert "工具结果" not in sent
    for figure in ("4865", "4719", "4568", "4480", "97.00", "98.07", "27894", "26867", "96.32", "146", "644", "WX-A-", "审签留痕"):
        assert figure not in sent, figure
    # 对照：不设开关时（默认），语言组织这一步会把工具结果发给模型
    monkeypatch.delenv("WX_LLM_PHRASE")
    chat(sup, "看 11 月 30 日到 12 月 6 日的周报")
    assert "工具结果" in json.dumps(calls[-1]["json"], ensure_ascii=False) and "4865" in json.dumps(calls[-1]["json"])
