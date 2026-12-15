"""三项修订：版本对比 from/to、口语完成情况路由、数字守卫归一化。"""
import httpx
import pytest

from app.agent import nlu
from helpers import WEEK, chat, data, dumps, err, preview, two_step

COLLOQUIAL = "帮我看看上周各条产线到底完成得怎么样"

DIFF_KEYS = {"mes.planned_qty", "mes.completed_qty", "mes.inspected_qty", "mes.qualified_qty",
             "mes.plan_completion_rate", "mes.inspection_pass_rate",
             "coverage.required", "coverage.approved", "coverage.missing", "coverage.not_approved",
             "erp.active_due_orders", "erp.order_qty"}


def _publish_two_versions(client):
    sup = client("supervisor")
    v1 = two_step(sup, "/api/reports/publish", {**WEEK, "scope": "ALL"})["published"]
    two_step(sup, "/api/daily/WX-A-20261203/approve")
    v2 = two_step(sup, "/api/reports/publish", {**WEEK, "scope": "ALL"})["published"]
    assert (v1["report_no"], v2["report_no"]) == ("RPT-W-20261130-ALL-v1", "RPT-W-20261130-ALL-v2")
    return sup, v1, v2


def test_compare_diff_has_from_and_to(client):
    sup, v1, v2 = _publish_two_versions(client)
    d = data(sup.get("/api/reports/published/RPT-W-20261130-ALL-v2", params={"compare_to": "v1"}))
    assert d["compare_to"] == {"report_no": "RPT-W-20261130-ALL-v1", "version": "v1"}
    diff = d["diff"]
    assert set(diff) == DIFF_KEYS
    for key, item in diff.items():
        assert {"current", "compare_to", "from", "to", "delta"} <= set(item), (key, item)
        assert item["from"] == item["compare_to"], (key, item)
        assert item["to"] == item["current"], (key, item)
    # from 是对比版本（v1）的值，to 是当前版本（v2）的值
    s1, s2 = v1["snapshot"], v2["snapshot"]
    for field in ("planned_qty", "completed_qty", "inspected_qty", "qualified_qty"):
        item = diff[f"mes.{field}"]
        assert item["from"] == s1["mes"][field] and item["to"] == s2["mes"][field]
        assert item["delta"] == item["to"] - item["from"]
    for field in ("plan_completion_rate", "inspection_pass_rate"):
        item = diff[f"mes.{field}"]
        assert item["from"] == s1["mes"][field]["value"] and item["to"] == s2["mes"][field]["value"]
        assert item["delta"] == round(item["to"] - item["from"], 4)
    ap = diff["coverage.approved"]
    assert (ap["from"], ap["to"], ap["delta"]) == (8, 9, 1)
    na = diff["coverage.not_approved"]
    assert (na["from"], na["to"], na["delta"]) == (1, 0, -1)
    assert diff["mes.planned_qty"]["from"] == 4865
    assert diff["erp.order_qty"]["from"] == diff["erp.order_qty"]["to"] == 2480


def test_compare_diff_direction_and_manager_view(client):
    sup, _, _ = _publish_two_versions(client)
    mgr = client("manager")
    # 反过来看 v1 对比 v2：from 取 v2 的值，to 取 v1 的值
    d = data(mgr.get("/api/reports/published/RPT-W-20261130-ALL-v1", params={"compare_to": "v2"}))
    ap = d["diff"]["coverage.approved"]
    assert (ap["from"], ap["to"], ap["delta"]) == (9, 8, -1)
    assert (ap["compare_to"], ap["current"]) == (9, 8)
    # 不带 compare_to 时不返回 diff；对比版本不存在时仍是 NOT_FOUND
    plain = data(mgr.get("/api/reports/published/RPT-W-20261130-ALL-v2"))
    assert "diff" not in plain and "compare_to" not in plain
    err(sup.get("/api/reports/published/RPT-W-20261130-ALL-v2", params={"compare_to": "v9"}), 404, "NOT_FOUND")


# ---------------------------------------------------------------- 口语完成情况问法

def _route(msg, state=None):
    p = nlu.parse(msg)
    return nlu.rule_intent(msg, p, state or {}), nlu.parse_period(msg, p)


def test_colloquial_status_question_goes_to_report_preview(client):
    sup = client("supervisor")
    d = chat(sup, COLLOQUIAL)
    assert d["intent"] == "report.preview" and d["outcome"] == "answered", d
    assert d["slots"] == {"type": "weekly", "period": "2026-11-23", "scope": "ALL"}
    ds = d["data_scope"]
    assert (ds["type"], ds["period_start"], ds["period_end"], ds["scope"]) == ("weekly", "2026-11-23", "2026-11-29", "ALL")
    card = [c for c in d["cards"] if c["type"] == "report"][0]["data"]
    assert (card["period_key"], card["period_start"], card["period_end"]) == ("W2026-11-23", "2026-11-23", "2026-11-29")
    # 数字与接口直接预览同一周一致，没有落到制度问答
    ref = preview(sup, "weekly", "2026-11-23", "ALL")
    assert card["mes"] == ref["mes"] and card["coverage"] == ref["coverage"]
    assert "2026-11-23 至 2026-11-29" in d["reply"]
    assert str(ref["mes"]["completed_qty"]) in d["reply"]
    assert ref["mes"]["plan_completion_rate"]["text"] in d["reply"]
    route = [s for s in d["trace"]["steps"] if s["key"] == "intent_route"][0]
    assert route["status"] == "ok" and route["mode"] == "rule"


def test_colloquial_status_question_keeps_role_limits(client):
    for who in ("line_a", "manager"):
        d = chat(client(who), COLLOQUIAL)
        assert d["intent"] == "report.preview", d
        assert d["outcome"] == "denied" and d["code"] == "FORBIDDEN_ROLE"
        assert not d["cards"] and "6355" not in dumps(d)


@pytest.mark.parametrize("msg,ptype,period,key", [
    (COLLOQUIAL, "weekly", "2026-11-23", "W2026-11-23"),
    ("上周两条产线干得咋样？", "weekly", "2026-11-23", "W2026-11-23"),
    ("上个星期各产线生产情况如何", "weekly", "2026-11-23", "W2026-11-23"),
    ("上礼拜各条线任务完成得怎么样啊", "weekly", "2026-11-23", "W2026-11-23"),
    ("看下上周 A 线完成情况", "weekly", "2026-11-23", "W2026-11-23"),
    ("这周各条线完成得怎么样", "weekly", "2026-12-06", "W2026-11-30"),
    ("本周全厂生产进度如何？", "weekly", "2026-12-06", "W2026-11-30"),
    ("11 月 30 日那一周各条产线完成得怎么样", "weekly", "2026-11-30", "W2026-11-30"),
    ("11 月 30 日到 12 月 6 日各条产线完成得怎么样", "weekly", "2026-11-30", "W2026-11-30"),
    ("上个月各产线完成得怎么样", "monthly", "2026-11", "M2026-11"),
    ("11 月各条产线生产情况怎么样", "monthly", "2026-11", "M2026-11"),
])
def test_colloquial_variants_route_and_period(msg, ptype, period, key):
    intent, per = _route(msg)
    assert intent == "report.preview", msg
    assert (per["type"], per["period"], per["period_key"]) == (ptype, period, key), (msg, per)


def test_colloquial_variants_in_chat(client):
    sup = client("supervisor")
    d = chat(sup, "看下上周 A 线完成情况")
    assert d["intent"] == "report.preview" and d["outcome"] == "answered"
    assert d["slots"] == {"type": "weekly", "period": "2026-11-23", "scope": "A"}
    d2 = chat(sup, "上个月各产线完成得怎么样")
    assert d2["intent"] == "report.preview" and d2["outcome"] == "answered"
    assert d2["slots"]["type"] == "monthly" and "96.32%" in d2["reply"]
    # 没说周期时照旧追问周期，而不是答制度
    d3 = chat(sup, "各条产线完成得怎么样")
    assert d3["intent"] == "report.preview" and d3["outcome"] == "need_slot" and d3["missing_fields"] == ["period"]


def test_last_week_is_week_before_cutoff_week():
    assert nlu.last_week_monday() == "2026-11-23"
    for msg in ("上周的周报", "看看上一周周报", "上个星期的周报"):
        intent, per = _route(msg)
        assert intent == "report.preview", msg
        assert (per["type"], per["period"], per["period_key"]) == ("weekly", "2026-11-23", "W2026-11-23"), msg
    # 「上上周」不当作上周；话里带日期的周报仍以日期为准
    assert _route("上上周的周报")[1]["period"] is None
    assert _route("看 11 月 30 日到 12 月 6 日的周报")[1]["period_key"] == "W2026-11-30"
    assert _route("本周周报")[1]["period_key"] == "W2026-11-30"
    assert _route("看周报")[1]["period"] is None


@pytest.mark.parametrize("msg", [
    "日报怎么填",
    "完工量如何填写",
    "日报必填哪些内容",
    "主管审核留档规范有什么要求？",
    "补报有什么规定",
    "生产情况如何统计",
    "产线生产流程怎么样",
    "上周的日报没交，按制度怎么处理",
    "各条产线的完成情况要走什么流程上报",
])
def test_policy_questions_not_misrouted(msg):
    intent, _ = _route(msg)
    assert intent != "report.preview", msg
    if "上报" not in msg:
        assert intent == "kb.ask", (msg, intent)


@pytest.mark.parametrize("msg,expected", [
    ("11 月月报里的计划完成率怎么算？", "metric.explain"),
    ("上周完成率是多少", "metric.explain"),
    ("我 12 月 3 日的日报审核了吗", "daily.query"),
    ("12 月 3 日的日报怎么样了", "daily.query"),
    ("补报 12 月 2 日的生产情况", "daily.fill"),
    ("看 11 月 30 日到 12 月 6 日的周报", "report.preview"),
    ("签发 11 月月报", "report.publish"),
    ("最新周报", "report.lookup"),
    ("还有哪些日报没通过审核", "coverage.query"),
    ("怎么用", "help"),
])
def test_existing_routes_unchanged(msg, expected):
    assert _route(msg)[0] == expected, msg


def test_how_about_no_longer_falls_into_kb(client):
    # 兜底制度规则里的「怎么」不再匹配「怎么样」
    assert _route("今天天气怎么样")[0] == "unknown"
    assert _route("12 月 3 日 A 线完成得怎么样")[0] != "kb.ask"
    assert _route("这个怎么办")[0] == "kb.ask"
    sup, a = client("supervisor"), client("line_a")
    d = chat(sup, "今天天气怎么样")
    assert d["intent"] == "unknown" and not d["citations"]
    # 原有制度问答照常命中条款
    d2 = chat(a, "日报必填哪些内容")
    assert d2["intent"] == "kb.ask" and d2["outcome"] == "answered" and d2["citations"]
    d3 = chat(sup, "主管审核留档规范有什么要求？")
    assert d3["intent"] == "kb.ask" and any(c["doc_id"] == "KN-04" for c in d3["citations"])
    d4 = chat(a, "日报被退回以后怎么修改，有什么要求")
    assert d4["intent"] != "report.preview"


# ---------------------------------------------------------------- 数字守卫

WEEK_FACTS = ("周报 2026-11-30 至 2026-12-06（两线合计）预览，未签发：MES 计划 4865 件、完工 4719 件、检验 4568 件、"
              "合格 4480 件，计划完成率 97.00%，检验合格率 98.07%；ERP 到期有效工单 7 单、共 2480 件。")


@pytest.mark.parametrize("text,facts", [
    ("截至 12 月 6 日", "截止 2026-12-06"),                    # 中文日期对 ISO 日期的前导 0
    ("11 月 30 日到 12 月 6 日这一周", WEEK_FACTS),
    ("第 03 条", "见第 3 条"),
    ("计划 4,865 件、完工 4,719 件", WEEK_FACTS),               # 回答带千分位
    ("共 1234567 件", "合计 1,234,567 件"),                    # 工具结果带千分位
    ("共 1,234.50 件", "合计 1234.5 件"),
    ("计划完成率 97%", WEEK_FACTS),                            # 百分数去尾零
    ("计划完成率 97.0 %，检验合格率 98.070％", WEEK_FACTS),
    ("合格率 98.50%", "合格率 98.5%"),
    ("计划完成率是 97.00", WEEK_FACTS),                         # 省略百分号的原数照旧可用
    ("4865、4719、4568、4480，97.00%、98.07%，7 单 2480 件", WEEK_FACTS),
    ("没有数字的回答", WEEK_FACTS),
])
def test_number_guard_accepts_same_number_in_other_notation(text, facts):
    assert nlu.number_guard(text, facts) is True, (text, facts)


@pytest.mark.parametrize("text,facts", [
    ("还差 146 件", WEEK_FACTS),                               # 4865 - 4719，回答里新算的差
    ("四项合计 18632 件", WEEK_FACTS),                          # 新算的和
    ("计划完成率约 97.0%，合格率约 98.1%", WEEK_FACTS),          # 四舍五入
    ("合格率 98%", WEEK_FACTS),
    ("合格率 0.9807", WEEK_FACTS),                             # 百分数换算成小数
    ("未完成比例 3%", WEEK_FACTS),                              # 100% - 97%
    ("完工 4719%", WEEK_FACTS),                                # 件数不能当百分数用
    ("计划 48650 件", WEEK_FACTS),
    ("计划 486 件", WEEK_FACTS),
    ("计划 4865.5 件", WEEK_FACTS),
    ("共 60 件", "截止 2026-12-06"),                           # 去前导 0 不等于补尾 0
    ("共 1,234 件", "A 线 1 条、B 线 234 件"),                  # 千分位写法必须整体对上
    ("共 4,865,000 件", WEEK_FACTS),
    ("计划完成率是 12345.67%，一共 999999 件。", WEEK_FACTS),
])
def test_number_guard_rejects_numbers_not_in_facts(text, facts):
    assert nlu.number_guard(text, facts) is False, (text, facts)


class _Resp:
    def __init__(self, text):
        self.status_code = 200
        self._text = text

    def json(self):
        return {"choices": [{"message": {"content": self._text}}], "usage": {"prompt_tokens": 9, "completion_tokens": 5}}


@pytest.fixture
def live_reply(monkeypatch):
    from app import llm
    llm.reset_state()
    monkeypatch.setenv("LLM_API_KEY", "sk-test-not-a-real-key-0002")

    def install(text):
        monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Resp(text))
    yield install
    llm.reset_state()


def _generate_step(d):
    return [s for s in d["trace"]["steps"] if s["key"] == "generate"][0]


def test_live_reply_with_reformatted_numbers_is_kept(client, live_reply):
    text = ("11 月 30 日至 12 月 6 日这一周两线合计：计划 4,865 件、完工 4,719 件，"
            "计划完成率 97%，检验合格率 98.07%，目前属于部分数据。")
    live_reply(text)
    d = chat(client("supervisor"), "看 11 月 30 日到 12 月 6 日的周报")
    assert d["outcome"] == "answered" and d["mode"] == "live"
    assert d["reply"] == text
    gen = _generate_step(d)
    assert gen["status"] == "ok" and gen["mode"] == "live"


def test_live_reply_with_computed_numbers_still_falls_back(client, live_reply):
    # 674 是模型自己拿 4719 除以 7 天算出来的，工具结果里没有
    live_reply("11 月 30 日至 12 月 6 日这一周计划 4,865 件、完工 4,719 件，平均每天完工约 674 件，计划完成率约 97.0%。")
    d = chat(client("supervisor"), "看 11 月 30 日到 12 月 6 日的周报")
    assert d["outcome"] == "answered"
    assert "674" not in d["reply"] and "4,865" not in d["reply"]
    assert "4865" in d["reply"] and "97.00%" in d["reply"]
    assert _generate_step(d)["status"] == "fallback"


def test_backend_gap_numbers_can_be_quoted_by_model(client, live_reply):
    # 差值由后端算好写进模板（4865 - 4719 = 146，4568 - 4480 = 88），属于工具结果里的数字，模型复述能通过守卫
    text = "这一周完工 4,719 件，比计划的 4,865 件少 146 件；检验后不合格 88 件。"
    live_reply(text)
    sup = client("supervisor")
    d = chat(sup, "11 月 30 日到 12 月 6 日的周报里完工比计划少多少件")
    assert d["intent"] == "report.preview" and d["outcome"] == "answered"
    assert d["reply"] == text
    gen = _generate_step(d)
    assert gen["status"] == "ok" and gen["mode"] == "live"
    # 差一件就不是后端给的数，照旧回退模板，模板里带着后端算好的差值
    live_reply("这一周完工比计划少 147 件。")
    d2 = chat(sup, "11 月 30 日到 12 月 6 日的周报里完工比计划少多少件")
    assert _generate_step(d2)["status"] == "fallback"
    assert "完工比计划少 146 件，检验后不合格 88 件。" in d2["reply"] and "147" not in d2["reply"]


def test_gap_text_cases():
    from app.agent import harness
    mes = {"planned_qty": 100, "completed_qty": 90, "inspected_qty": 86, "qualified_qty": 80}
    assert harness.gap_text(mes) == "完工比计划少 10 件，检验后不合格 6 件。"
    assert harness.gap_text(dict(mes, completed_qty=120, inspected_qty=120, qualified_qty=120)) == "完工比计划多 20 件，检验后不合格 0 件。"
    assert harness.gap_text(dict(mes, completed_qty=100)) == "完工与计划持平，检验后不合格 6 件。"
    # 计划或检验为 0（比率显示「不适用」）、数量缺失时，不说对应的那一半；都没有就整句不出
    assert harness.gap_text(dict(mes, planned_qty=0)) == "检验后不合格 6 件。"
    assert harness.gap_text(dict(mes, inspected_qty=0, qualified_qty=0)) == "完工比计划少 10 件。"
    assert harness.gap_text(dict(mes, qualified_qty=None)) == "完工比计划少 10 件。"
    assert harness.gap_text({"planned_qty": 0, "completed_qty": 0, "inspected_qty": 0, "qualified_qty": 0}) == ""
    assert harness.gap_text({}) == ""
