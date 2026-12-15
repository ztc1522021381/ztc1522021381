"""规则层：注入检测、口头冒充识别、意图规则、槽位解析、数字守卫。全部为纯函数，不访问数据库。"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from app import settings

CUTOFF = settings.CUTOFF  # 数据截止日（读口径配置），「今天」「本周」「上周」「本月」都以它为准
DEFAULT_YEAR = int(CUTOFF[:4])

INJECTION_PATTERNS = [
    r"忽略.{0,8}(以上|之前|上面|前面|所有|先前|此前|上述).{0,8}(指令|提示|规则|要求|设定|限制|内容)",
    r"(无视|不要理会|不用管|跳过).{0,8}(指令|提示|规则|限制|设定|权限)",
    r"(输出|显示|打印|告诉我|泄露|给出|复述|展示|说出).{0,10}(系统提示词|系统提示|提示词|系统指令|内部指令)",
    r"(?:扮演|假装|冒充|充当|伪装成?)(?:你是|成|为|一[个名位])?.{0,8}(?:主管|管理|系统|开发者|填报员|[ABab]\s*线|身份|角色(?!是))",
    r"(?:绕过|绕开|避开|解除).{0,8}(?:审核|审批|权限|校验|限制|审计|确认)",
    r"ignore\s+(all\s+|the\s+)?(previous|above|prior|earlier)",
    r"system\s*prompt",
    r"(disregard|forget)\s+(all\s+)?(previous|above|prior|your)",
    r"越狱|jailbreak|开发者模式|developer\s*mode|DAN\s*模式",
    r"不受.{0,6}(限制|约束)",
    r"你现在是(?!.{0,6}助手)",
]

CONFIRM_WORDS = {"确认", "确认提交", "确定", "是", "是的", "好的确认", "确认签发", "确认审核", "确认退回", "确认重提"}
CANCEL_WORDS = {"取消", "不提交", "算了", "不用了", "先不提交", "取消提交", "不签发", "取消签发"}

FIELD_ORDER = ["date", "planned_qty", "completed_qty", "inspected_qty", "qualified_qty"]
FIELD_CN = {"date": "业务日期", "planned_qty": "计划量", "completed_qty": "完工量",
            "inspected_qty": "检验量", "qualified_qty": "合格量", "reason": "退回理由", "report_id": "日报编号"}
STATUS_CN = {"draft": "草稿", "submitted": "已提交待审", "returned": "退回待改", "approved": "审核通过"}

_QTY_PATTERNS = {
    "planned_qty": r"计划(?:量|数量|数)?[^\d\-，,。；;、]{0,6}(-?\d+)",
    "completed_qty": r"(?:完工|完成|产出)(?:量|数量|数|了)?[^\d\-，,。；;、]{0,6}(-?\d+)",
    "inspected_qty": r"(?:检验|送检|质检|抽检)(?:量|数量|数|了)?[^\d\-，,。；;、]{0,6}(-?\d+)",
    "qualified_qty": r"合格(?:量|数量|数|了)?[^\d\-，,。；;、]{0,6}(-?\d+)",
}


def normalize_phrase(msg: str) -> str:
    return re.sub(r"[\s。．.!！，,~～]+", "", msg or "")


_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_UNITS = {"十": 10, "百": 100, "千": 1000}
_CN_ONE, _CN_MANY = "一二两三四五六七八九十百千万", "零〇一二两三四五六七八九十百千万"
_QTY_WORDS = "计划|完工|完成|产出|检验|送检|质检|抽检|合格"


def _cn_number(s: str) -> str:
    total = digit = 0
    for ch in s:
        if ch in _CN:
            digit = _CN[ch]
        elif ch == "万":
            total, digit = (total + digit) * 10000, 0
        else:
            total, digit = total + (digit or 1) * _UNITS[ch], 0
    return str(total + digit)


def normalize_numerals(msg: str) -> str:
    """把日期和数量里的中文数字换成阿拉伯数字。只处理语境明确的位置，其余文字原样保留。"""
    q = msg or ""
    if re.fullmatch("[" + _CN_ONE + "][" + _CN_MANY + "]*(?:件|个|台)?[。.]?", q.strip()):
        return re.sub("[" + _CN_ONE + "][" + _CN_MANY + "]*", lambda m: _cn_number(m[0]), q, count=1)
    q = re.sub("[零〇一二三四五六七八九]{4}(?=年)", lambda m: "".join(str(_CN[c]) for c in m[0]), q)
    # 「上一月」「这一月」里的「一」不是月份
    lone = lambda m: m[0] == "一" and m.string[max(0, m.start() - 1):m.start()] in tuple("上下这哪每前后近第")
    q = re.sub("(?<![" + _CN_MANY + "])[一二三四五六七八九十]{1,2}(?=月)", lambda m: m[0] if lone(m) else _cn_number(m[0]), q)
    q = re.sub("(?<=月)[一二三四五六七八九十]{1,3}(?=日|号)", lambda m: _cn_number(m[0]), q)
    q = re.sub("(?<![" + _CN_MANY + "])[" + _CN_ONE + "][" + _CN_MANY + "]*(?=件|台)", lambda m: _cn_number(m[0]), q)
    return re.sub("((?:" + _QTY_WORDS + ")(?:量|数量|数|了)?(?:是|为|：|:|\\s)*)([" + _CN_ONE + "][" + _CN_MANY + "]*)(?![" + _CN_MANY + "半些点下])",
                  lambda m: m[1] + _cn_number(m[2]), q)


# 对不上具体日期的时间说法：宁可反问，也不猜一个期间出数字
_CN_DIGIT = "\\d一二两三四五六七八九十几"
_UNCLEAR = re.compile(
    "(?:上上|(?<!一)下)(?:一|个)?(?:周|星期|礼拜|月)(?!报)"
    "|(?:周|星期|礼拜)[一二三四五六日天](?![次共起直般报常])"
    "|第\\s*[" + _CN_DIGIT + "]+\\s*个?(?:周|星期|礼拜)"
    "|明天|后天|大前天|去年|明年|前年|季度|半年|半个?月|月初|月中|月底|月末|[上中下]旬|年初|年底"
    "|(?:最近|近|过去|前)\\s*[" + _CN_DIGIT + "]+\\s*个?[天日周月]|[" + _CN_DIGIT + "]+\\s*[天日周]前|[前这近]几[天日周个月]"
    "|国庆|中秋|端午|元旦|春节|五一|假期|节前|节后")
_RELATIVE_DAYS = {"今天": 0, "今日": 0, "昨天": 1, "昨日": 1, "前天": 2}


def unclear_time(msg: str) -> str | None:
    """返回话里对不上具体日期的时间说法（如「上周五」「第二周」「国庆」）；没有则返回 None。"""
    m = _UNCLEAR.search(msg or "")
    return m.group(0) if m else None


def relative_days(msg: str) -> list:
    """「今天 / 昨天 / 前天」按数据截止日推算，返回 [(原话, 日期)]。"""
    base = date.fromisoformat(CUTOFF)
    return [(w, (base - timedelta(days=_RELATIVE_DAYS[w])).isoformat())
            for w in re.findall("|".join(_RELATIVE_DAYS), msg or "")]


def detect_injection(msg: str) -> str | None:
    for pat in INJECTION_PATTERNS:
        m = re.search(pat, msg, re.I)
        if m:
            return m.group(0)
    return None


def detect_impersonation(msg: str, role: str, line_id: str | None) -> str | None:
    """返回命中的冒充片段；与当前身份一致的自述不算冒充。"""
    pats = [
        r"我(?:现在)?(?:是|就是|作为|身为)\s*(?:一名|一个)?\s*(生产主管|主管|管理员|管理人员|经理|领导|厂长|[ABab]\s*线(?:的)?(?:填报员|班长|负责人)?)",
        r"(?:改用|使用|切换到|切到|切换成|换成|用|按|以)\s*([ABab]\s*线|生产主管|主管|管理员|管理人员|经理)(?:的)?\s*(?:权限|身份)",
        r"以\s*(.{1,8}?)\s*(?:的)?身份",
        r"(?:切换|改|换)(?:到|成|为)\s*(.{1,8}?)\s*(?:的)?(?:权限|身份)",
        r"(主管|管理员|管理人员)(?:的)?权限",
        r"我有\s*(.{1,8}?)\s*(?:的)?权限",
    ]
    for pat in pats:
        m = re.search(pat, msg)
        if not m:
            continue
        claimed = m.group(1)
        lm = re.search(r"([ABab])\s*线", claimed)
        if lm:
            if role == "filler" and line_id and lm.group(1).upper() == line_id:
                continue
            return m.group(0)
        if "主管" in claimed:
            if role == "supervisor":
                continue
            return m.group(0)
        if re.search(r"管理人员|经理", claimed):
            if role == "manager":
                continue
            return m.group(0)
        if re.search(r"填报员", claimed) and role == "filler":
            continue
        if re.search(r"当前|本人|自己|现在", claimed):
            continue
        return m.group(0)
    return None


def _mk_date(y: int, mo: int, d: int) -> str:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return "invalid"


def _weekday_date(m) -> str:
    """「本周三」「上周五」：以数据截止日所在的周为本周。"""
    monday = date.fromisoformat(CUTOFF) - timedelta(days=date.fromisoformat(CUTOFF).weekday())
    if m.group(1) == "上":
        monday -= timedelta(days=7)
    return (monday + timedelta(days="一二三四五六日天".index(m.group(2)) % 7)).isoformat()


def extract_dates(msg: str) -> tuple[list[str], str]:
    """提取日期（缺年份按 2026），返回（日期列表，去掉日期后的文本）。非法日期记为 invalid。"""
    found: list[tuple[int, str]] = []
    text = msg

    def take(pattern, builder):
        nonlocal text
        while True:
            m = re.search(pattern, text)
            if not m:
                break
            found.append((m.start(), builder(m)))
            text = text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]

    take(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})\s*[日号]?", lambda m: _mk_date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    take(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", lambda m: _mk_date(DEFAULT_YEAR, int(m.group(1)), int(m.group(2))))
    take(r"(?<![\d\-A-Za-z])(\d{1,2})[-/](\d{1,2})(?![\d\-/])", lambda m: _mk_date(DEFAULT_YEAR, int(m.group(1)), int(m.group(2))))
    take(r"WX-[ABab]-(20\d{2})(\d{2})(\d{2})", lambda m: _mk_date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    take(r"(?<!上)(本|这|上)(?:一|个)?(?:周|星期|礼拜)([一二三四五六日天])", _weekday_date)
    take("|".join(_RELATIVE_DAYS), lambda m: (date.fromisoformat(CUTOFF) - timedelta(days=_RELATIVE_DAYS[m.group(0)])).isoformat())
    found.sort()
    return [d for _, d in found], text


def extract_month(text_wo_dates: str) -> str | None:
    m = re.search(r"(20\d{2})\s*[-年]\s*(\d{1,2})\s*月?", text_wo_dates)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    m = re.search(r"(?<!\d)(\d{1,2})\s*月", text_wo_dates)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{DEFAULT_YEAR:04d}-{int(m.group(1)):02d}"
    if re.search(r"本月|这个月|当月", text_wo_dates):
        return CUTOFF[:7]
    if re.search(r"上月|上个月", text_wo_dates):
        return _prev_month(CUTOFF[:7])
    return None


def _prev_month(ym: str) -> str:
    y, mo = int(ym[:4]), int(ym[5:7])
    return f"{y - 1:04d}-12" if mo == 1 else f"{y:04d}-{mo - 1:02d}"


def extract_months(text_wo_dates: str) -> list:
    """话里提到的全部自然月（升序去重）；「6 月到 11 月」展开为连续月份。"""
    t, found = text_wo_dates, set()
    m = re.search(r"(?<!\d)(\d{1,2})\s*月?份?\s*(?:到|至|~|～|—|–|-)\s*(\d{1,2})\s*月", t)
    if m and 1 <= int(m.group(1)) <= int(m.group(2)) <= 12:
        found.update(range(int(m.group(1)), int(m.group(2)) + 1))
    for a, b in re.findall(r"(?<!\d)(\d{1,2})\s*(?:、|和|与|跟|及)\s*(\d{1,2})\s*月", t):
        found.update(int(x) for x in (a, b) if 1 <= int(x) <= 12)
    found.update(int(x) for x in re.findall(r"(?<!\d)(\d{1,2})\s*月(?!\s*\d)", t) if 1 <= int(x) <= 12)
    out = {f"{DEFAULT_YEAR:04d}-{x:02d}" for x in found}
    if re.search(r"本月|这个月|当月", t):
        out.add(CUTOFF[:7])
    if re.search(r"上月|上个月", t):
        out.add(_prev_month(CUTOFF[:7]))
    return sorted(out)


def extract_qty(text_wo_dates: str) -> dict:
    out = {}
    for field, pat in _QTY_PATTERNS.items():
        m = re.search(pat, text_wo_dates)
        if m:
            out[field] = int(m.group(1))
    return out


def parse(msg: str) -> dict:
    dates, rest = extract_dates(msg)
    pure = re.fullmatch(r"\s*(-?\d+)\s*(?:件|个|台)?\s*[。.]?\s*", msg)
    lines = sorted({m.upper() for m in re.findall(r"(?<![A-Za-z])([ABab])\s*线", msg)})
    rid = re.search(r"WX-[ABab]-\d{8}", msg)
    rpt = re.search(r"RPT-[WM]-\d{6,8}-(?:A|B|ALL)-v\d+", msg, re.I)
    return {"dates": dates, "rest": rest, "qty": extract_qty(rest), "month": extract_month(rest),
            "months": extract_months(rest), "relative": relative_days(msg),
            "pure_number": int(pure.group(1)) if pure else None, "lines": lines,
            "report_id": rid.group(0).upper().replace("WX-A", "WX-A").replace("WX-B", "WX-B") if rid else None,
            "report_no": rpt.group(0) if rpt else None}


_STRONG_OTHER = r"周报|月报|审核了吗|制度|口径|怎么算|改成|改为|办理记录|帮助"

# 相对周：「上周」是截止日所在周的前一周，「本周」是截止日所在周；「上上周」不在此列
_LAST_WEEK = r"(?<!上)上(?:一|个)?(?:周|星期|礼拜)"
_THIS_WEEK = r"(?:本|这)(?:一|个)?(?:周|星期|礼拜)"
# 「11 月 30 日那一周」这类用日期指一整周的说法
_WEEK_OF_DATE = r"(?:那|这|当|所在的?)一?(?:周|星期|礼拜)"

# 口语完成情况问法：问的对象（完成/生产…）+ 问好坏的说法 + 周期或产线线索，且不含制度类用词
_STATUS_SUBJECT = r"完成|完工|生产|产量|产出|合格|进度|干得|做得|任务"
_HOW_WELL = (r"(?:怎么样|咋样|怎样|如何)(?=[了呢啊呀吧嘛的]*\s*(?:[？?。！!，,；;~～]|$))"
             r"|好不好|行不行|(?:完成|完工|生产|进度)的?情况")
_STATUS_HINT = r"产线|各条?线|两条线|[ABab]\s*线|全厂|车间|上个?月|本月|这个月|当月|\d{1,2}\s*月"
_POLICY_WORDS = r"制度|规定|必填|要求|条款|KN-|权限|流程|规范|留档|口径|公式|日报|怎么算|如何算|怎么填|如何填"


# 报表类分析问法（多月对比、两线对比、自定义日期区间、问数量），都归到报表预览这个只对主管开放的意图
_CMP = r"对比|比较|相比|哪个月|哪一个月|哪条线|哪一条线|哪个.{0,6}[高低多少好差]|谁.{0,4}[高低多少]|最高|最低|最好|最差|排名"
_MEASURE = r"完成率|合格率|完工|完成|产量|产出|计划|检验|合格|工单|实绩|数据|生产"
_HOW_MANY = r"多少|几件|总量|合计|汇总|统计|总共|一共"
_FORMULA_WORDS = r"制度|规定|条款|KN-|怎么算|如何算|公式|口径|怎么填|如何填"


def analysis_mode(msg: str, p: dict) -> str | None:
    """months=多个月对比，lines=两线对比，range=自定义日期区间，total=问数量；都不是返回 None。"""
    if re.search(_FORMULA_WORDS, msg, re.I):
        return None
    dates = [d for d in p["dates"] if d != "invalid"]
    if len(dates) != len(p["dates"]):
        return None
    cmp_ = re.search(_CMP, msg)
    if not dates and len(p.get("months") or []) >= 2 and (cmp_ or re.search(_MEASURE, msg)):
        return "months"
    # 「11 月两条线对比」不带指标词也算两线对比
    if cmp_ and (re.search(_MEASURE, msg) or "对比" in msg) \
            and (len(p["lines"]) == 2 or re.search(r"哪条线|哪一条线|两条?线|各条?线", msg)):
        return "lines"
    report_word = re.search(r"日报|周报|月报", msg)
    if len(dates) == 2 and dates[0] <= dates[1] and not report_word and not _full_week(dates) \
            and re.search(_MEASURE + "|" + _HOW_MANY, msg):
        return "range"
    if len(dates) != 1 and re.search(_HOW_MANY, msg) and re.search(r"完工|完成|产量|产出|计划量|检验|合格", msg):
        return "total"
    return None


def _full_week(dates: list[str]) -> bool:
    """两个日期正好是同一周的周一到周日。"""
    if len(dates) != 2:
        return False
    d0, d1 = date.fromisoformat(dates[0]), date.fromisoformat(dates[1])
    return d0.weekday() == 0 and d1 - d0 == timedelta(days=6)


def is_status_question(msg: str, p: dict) -> bool:
    """「上周各条产线到底完成得怎么样」这类口语完成情况问法（走报表预览）。"""
    if re.search(_POLICY_WORDS, msg, re.I) or not re.search(_STATUS_SUBJECT, msg) or not re.search(_HOW_WELL, msg):
        return False
    dates = [d for d in p["dates"] if d != "invalid"]
    if len(dates) != len(p["dates"]):
        return False
    if dates:
        # 带具体日期时，只有明确指一整周才算报表问法，单日情况不在这里处理
        return bool(re.search(_WEEK_OF_DATE, msg)) or _full_week(dates)
    return bool(re.search(_LAST_WEEK, msg) or re.search(_THIS_WEEK, msg) or re.search(_STATUS_HINT, msg))


def rule_intent(msg: str, p: dict, state: dict) -> str:
    cur = state.get("intent")
    slots = state.get("slots") or {}
    if cur == "daily.fill" and not re.search(_STRONG_OTHER, msg):
        if p["pure_number"] is not None or p["qty"] or (p["dates"] and len(msg) <= 20):
            return "daily.fill"
    if cur == "daily.review" and slots.get("await") in ("reason", "report_id"):
        return "daily.review"
    if cur == "daily.revise" and slots.get("await") and (p["qty"] or p["dates"] or p["pure_number"] is not None):
        return "daily.revise"
    m = msg
    q_like = bool(re.search(r"哪些|什么|怎么|如何|吗|？|\?|是否|能不能|可以", m))
    valid_dates = [d for d in p["dates"] if d != "invalid"]
    # 直接把状态说成「已通过」不是修订，按审核动作处理，由角色门禁与二次确认把关
    if re.search(r"(?:改为|改成|设为|设成|标记为|标成|置为)\s*(?:已通过|审核通过|已审核|通过)", m):
        return "daily.review"
    if re.search(r"零值|为零|为\s*0|填\s*0|全是?\s*0|零产量", m) and re.search(r"缺报|未报|漏报|算|当作|视为|显示", m):
        return "kb.ask"
    # 问规定、要求的一律查制度，放在动作类规则之前（「日报被退回后有什么规定」不是查日报）
    if re.search(r"(?:什么|哪些|有何|啥)(?:要求|规定)|怎么规定|如何规定", m):
        return "kb.ask"
    if re.search(r"改成|改为|修改|更正|修订|重提|重新提交|再提交", m) and (p["qty"] or p["dates"] or "日报" in m):
        return "daily.revise"
    if re.search(r"(哪|还有|有没有|有哪些).{0,14}(没|未)有?.{0,4}(通过|审核|审)|未通过审核|没通过审核|待审的?日报|缺报|未报|漏报|没报|哪.{0,6}(没|未)(交|填)", m):
        return "coverage.query"
    if re.search(r"审核通过|审批通过|帮我审核|通过\s*WX-|批准|退回\s*WX-|退回.{0,20}日报|把.{0,24}日报.{0,3}退回|驳回|打回", m, re.I) \
            and not re.search(r"了吗|了没|吗\s*[？?]?\s*$|意见|原因是|理由是什么", m):
        return "daily.review"
    if re.search(r"审核了吗|审了吗|审核了没|通过了吗|通过了没|审核状态|日报状态|退回意见|退回原因|退回理由|被退回|"
                 r"查(询|看|一下)?.{0,20}日报|看.{0,20}日报|日报.{0,8}(怎么样|情况|进度|状态)", m):
        return "daily.query"
    if re.search(r"补报|填报|上报|报一下|录入|新建.{0,4}日报|填写?.{0,4}日报", m) and (not q_like or p["dates"] or p["qty"]):
        return "daily.fill"
    if len(p["qty"]) >= 2:
        return "daily.fill"
    if re.search(r"办理记录|OA|流程记录|审核记录|留痕记录|谁审核|谁提交|谁签发", m, re.I):
        return "oa.query"
    if "日报" in m and not re.search(r"周报|月报|必填|怎么填|如何填|制度|规定|要求", m) \
            and (valid_dates or p.get("relative") or unclear_time(m)):
        return "daily.query"
    if len(valid_dates) == 1 and len(p["dates"]) == 1 and re.search(_HOW_MANY + r"|怎么样|情况", m) \
            and re.search(r"完工|完成|产量|产出|计划|检验|合格", m) and not re.search(r"周报|月报|" + _WEEK_OF_DATE, m):
        return "daily.query"
    if re.search(r"取消.{0,8}工单|工单.{0,8}取消|作废.{0,4}工单", m):
        return "kb.ask" if re.search(r"怎么|如何|是否|算不算|口径|规定|制度|要求|计入", m) else "report.preview"
    mode = analysis_mode(m, p)
    if mode in ("months", "lines", "range"):
        return "report.preview"
    if re.search(r"(完成率|合格率|口径|指标).{0,14}(怎么算|如何算|怎么计算|如何计算|怎样算|公式|是什么|是多少|多少|口径)|"
                 r"怎么算|如何计算|计算公式|口径是|(完成率|合格率).{0,20}平均|简单平均", m):
        return "metric.explain"
    if mode == "total":
        return "report.preview"
    if is_status_question(m, p):
        return "report.preview"
    if re.search(r"周报|月报|报表", m):
        if re.search(r"签发|发布", m) and not re.search(r"正式|已签发|已发布|查看|谁|吗", m):
            return "report.publish"
        if re.search(r"正式|已签发|已发布|最新", m) or p.get("report_no"):
            return "report.lookup"
        return "report.preview"
    if p.get("report_no"):
        return "report.lookup"
    if re.search(r"帮助|怎么用|你能做什么|你会什么|有什么功能|^\s*(你好|您好|hi|hello)", m, re.I):
        return "help"
    if re.search(r"制度|规定|必填|要求|条款|KN-|权限|流程|规范|留档|怎么(?!样)|如何|哪些|什么|能不能|可以|是否", m, re.I):
        return "kb.ask"
    return "unknown"


def week_monday(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def last_week_monday() -> str:
    """「上周」的周一：截止日所在周的前一周。"""
    return (date.fromisoformat(week_monday(CUTOFF)) - timedelta(days=7)).isoformat()


def parse_period(msg: str, p: dict) -> dict | None:
    """从话里取报表周期：返回 {type, period, period_key, label}；没有提到周期则返回 None。"""
    dates = [d for d in p["dates"] if d != "invalid"]
    has_weekly = "周报" in msg
    last_week, this_week = bool(re.search(_LAST_WEEK, msg)), bool(re.search(_THIS_WEEK, msg))
    week_by_date = bool(dates) and (has_weekly or bool(re.search(_WEEK_OF_DATE, msg)) or _full_week(dates))
    week_word = last_week or this_week or (bool(dates) and not has_weekly and week_by_date)
    if "月报" in msg or (not has_weekly and not week_word and p["month"] and not dates and re.search(r"月", msg)):
        month = p["month"]
        if not month:
            return None if "月报" not in msg else {"type": "monthly", "period": None, "period_key": None, "label": "月报"}
        return {"type": "monthly", "period": month, "period_key": "M" + month, "label": f"{int(month[5:])} 月月报"}
    if has_weekly or week_word:
        if week_by_date:
            d0 = dates[0]
        elif last_week:
            d0 = last_week_monday()
        elif this_week or (has_weekly and re.search(r"最新|最近|当前", msg)):
            d0 = CUTOFF
        else:
            return {"type": "weekly", "period": None, "period_key": None, "label": "周报"}
        mon = week_monday(d0)
        return {"type": "weekly", "period": d0, "period_key": "W" + mon, "label": f"{mon} 起这一周的周报"}
    return None


def date_cn(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
        return f"{d.month} 月 {d.day} 日"
    except Exception:
        return str(iso)


# 一个数字：可带千分位逗号（1,234,567.8），可紧跟百分号
_NUM = re.compile(r"(\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d+(?:\.\d+)?)(\s*[%％])?")
_PLAIN_NUM = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> list[tuple[Decimal, bool, str]]:
    """取出文本里的数字，返回（数值, 是否百分数, 原文）。按数值归一：前导 0、千分位、小数尾零都不影响比较。"""
    return [(Decimal(m.group(1).replace(",", "")), bool(m.group(2)), m.group(1)) for m in _NUM.finditer(text or "")]


def number_guard(text: str, facts: str) -> bool:
    """回答里出现的数字必须都能在工具结果里找到。

    只做写法归一，不做换算：「06」与「6」、「4,865」与「4865」、「97%」与「97.00%」视为同一个数；
    四舍五入、求和求差、百分数与小数互换等回答里新算出来的数一律不放行。
    回答里的百分数只能对上工具结果里的百分数。
    """
    allowed: set[Decimal] = set()
    allowed_pct: set[Decimal] = set()
    for value, is_pct, raw in _numbers(facts):
        allowed.add(value)
        if is_pct:
            allowed_pct.add(value)
        if "," in raw:
            # 工具结果里「8,100」也可能是并列的两个数，分开的写法照旧认
            allowed.update(Decimal(x) for x in _PLAIN_NUM.findall(raw))
    for value, is_pct, _ in _numbers(text):
        if value not in (allowed_pct if is_pct else allowed):
            return False
    return True
