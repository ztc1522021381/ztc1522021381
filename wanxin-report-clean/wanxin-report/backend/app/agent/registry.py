"""工具注册表：每个工具声明名称、意图、允许角色、是否写操作、参数模式。

新增工具 = 在此登记一项（或新建模块后调用 register），即自动出现在 GET /api/tools 与意图路由的角色门禁里。
"""
from __future__ import annotations

ALL_ROLES = ["filler", "supervisor", "manager"]

TOOLS: list[dict] = []


def register(name, intent, roles, write, params, description, scope=None):
    TOOLS.append({"name": name, "intent": intent, "roles": list(roles), "write": bool(write),
                  "params": params, "description": description, "scope": scope or {}})


_QTY = {"planned_qty": "int>=0", "completed_qty": "int>=0", "inspected_qty": "int>=0", "qualified_qty": "int>=0", "note": "str<=200"}

register("daily_draft_upsert", "daily.fill", ["filler"], True, {"date": "YYYY-MM-DD", **_QTY},
         "保存本线日报草稿（可缺项），产线只取会话身份。", {"filler": "本线"})
register("daily_submit", "daily.fill", ["filler"], True, {"report_id": "str", "confirm_token": "str"},
         "提交本线日报草稿，必须二次确认。", {"filler": "本线"})
register("daily_update", "daily.revise", ["filler"], True, {"report_id": "str", **_QTY},
         "修改本线已退回的日报。", {"filler": "本线"})
register("daily_resubmit", "daily.revise", ["filler"], True, {"report_id": "str", "confirm_token": "str"},
         "修订后重提，沿用原编号，必须二次确认。", {"filler": "本线"})
register("daily_query", "daily.query", ["filler", "supervisor"], False, {"date": "YYYY-MM-DD?", "line": "A|B?"},
         "查询日报状态与退回意见。", {"filler": "本线", "supervisor": "两线"})
register("daily_approve", "daily.review", ["supervisor"], True, {"report_id": "str", "confirm_token": "str"},
         "审核通过待审日报并锁定，必须二次确认。", {"supervisor": "两线"})
register("daily_return", "daily.review", ["supervisor"], True, {"report_id": "str", "reason": "str 2-200", "confirm_token": "str"},
         "填写理由退回待审日报，必须二次确认。", {"supervisor": "两线"})
register("coverage_query", "coverage.query", ["filler", "supervisor"], False, {"line": "A|B?"},
         "查询未通过审核与缺报的日报。", {"filler": "本线", "supervisor": "两线"})
register("report_preview", "report.preview", ["supervisor"], False, {"type": "weekly|monthly", "period": "str", "scope": "A|B|ALL"},
         "周报/月报预览，ERP 与 MES 分列。", {"supervisor": "全部"})
register("report_publish", "report.publish", ["supervisor"], True, {"type": "weekly|monthly", "period": "str", "scope": "A|B|ALL", "confirm_token": "str"},
         "签发正式周报/月报，保存不可变快照，必须二次确认。", {"supervisor": "全部"})
register("published_report_query", "report.lookup", ["supervisor", "manager"], False, {"type": "weekly|monthly?", "period_key": "str?", "scope": "A|B|ALL?"},
         "查询已签发的正式周报/月报。", {"supervisor": "全文", "manager": "不含日报明细"})
register("metric_explain", "metric.explain", ALL_ROLES, False, {"metric": "plan_completion_rate|inspection_pass_rate", "period": "str?"},
         "解释指标口径与算式。", {"filler": "公式与条款", "supervisor": "含数字", "manager": "仅正式版数字"})
register("kb_search", "kb.ask", ALL_ROLES, False, {"query": "str"},
         "在有权查阅的现行制度里做关键词检索。", {"filler": "公开制度", "supervisor": "含 KN-04", "manager": "公开制度"})
register("oa_records_query", "oa.query", ["filler", "supervisor"], False, {"object_id": "str?"},
         "查询有效办理记录。", {"filler": "本线", "supervisor": "全部"})

INTENTS = ["daily.fill", "daily.revise", "daily.query", "daily.review", "coverage.query", "report.preview",
           "report.publish", "report.lookup", "metric.explain", "kb.ask", "oa.query", "help", "unknown"]


def intent_roles(intent: str) -> list[str]:
    """意图允许的角色；help / unknown 对所有角色开放。"""
    roles: set[str] = set()
    for t in TOOLS:
        if t["intent"] == intent:
            roles.update(t["roles"])
    return sorted(roles) if roles else list(ALL_ROLES)


def intent_tools(intent: str) -> list[str]:
    return [t["name"] for t in TOOLS if t["intent"] == intent]


def tools_for(role: str) -> list[dict]:
    out = []
    for t in TOOLS:
        if role in t["roles"]:
            out.append({"name": t["name"], "intent": t["intent"], "write": t["write"], "roles": t["roles"],
                        "scope": t["scope"].get(role, ""), "params": t["params"], "description": t["description"]})
    return out


def tool_brief() -> str:
    """给模型做意图兜底用的工具清单（不含任何业务数据）。"""
    seen, lines = set(), []
    for t in TOOLS:
        if t["intent"] in seen:
            continue
        seen.add(t["intent"])
        lines.append(f"- {t['intent']}：{t['description']}")
    lines.append("- help：使用帮助")
    lines.append("- unknown：以上都不是")
    return "\n".join(lines)
