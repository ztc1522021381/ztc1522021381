"""制度知识库：只检索当前身份有权查阅的现行版本（本地关键词检索，无外网、无向量服务）。"""
from __future__ import annotations

import re

from ..core import ApiError

_STOP = {"怎么", "什么", "哪些", "哪个", "多少", "是否", "可以", "一下", "请问", "告诉", "我想", "知道", "如何", "么算", "是什", "的口", "里的"}
_KEYWORDS = ["计划完成率", "检验合格率", "合格率", "完成率", "口径", "必填", "退回", "修订", "重提", "提交", "审核", "发布", "签发",
             "版本", "权限", "部分数据", "未报", "缺报", "覆盖", "自然周", "自然月", "截止", "ERP", "工单", "留档", "留痕", "草稿",
             "分母", "不适用", "填报", "管理人员", "主管", "填报员", "正式", "预览", "锁定", "理由", "字段", "日报", "周报", "月报"]


def visible_audiences(role: str) -> tuple:
    return ("all", "supervisor") if role == "supervisor" else ("all",)


def _label(doc_id, version, clause_no) -> str:
    return f"{doc_id} {version} 第 {clause_no} 条"


def _citation(row) -> dict:
    text = row["text"]
    return {"doc_id": row["doc_id"], "version": row["version"], "clause_no": row["clause_no"], "title": row["title"],
            "quote": text if len(text) <= 200 else text[:200] + "…", "label": _label(row["doc_id"], row["version"], row["clause_no"])}


def _visible_clauses(db, role, doc_id=None):
    aud = visible_audiences(role)
    sql = ("SELECT doc_id, version, clause_no, title, text FROM kb_clauses "
           "WHERE status='active' AND audience IN (%s)" % ",".join("?" * len(aud)))
    args = list(aud)
    if doc_id:
        sql += " AND doc_id=?"
        args.append(doc_id)
    sql += " ORDER BY doc_id, clause_no"
    return db.execute(sql, args).fetchall()


def _terms(query: str):
    q = re.sub(r"[\s，。？！、；：,.?!;:“”\"'（）()《》<>【】\[\]]+", "", query or "")
    grams = {q[i:i + 2] for i in range(len(q) - 1)} - _STOP
    keys = [k for k in _KEYWORDS if k.lower() in q.lower()]
    return grams, keys


def search(db, role: str, query: str, limit: int = 3, doc_id: str | None = None) -> list:
    """按关键词打分返回引用对象列表；无匹配返回空列表。"""
    grams, keys = _terms(query)
    m_doc = re.search(r"KN-?0?(\d)", query or "", flags=re.I)
    want_doc = doc_id or (f"KN-0{m_doc.group(1)}" if m_doc else None)
    m_clause = re.search(r"(\d\.\d)", query or "")
    scored = []
    aud = visible_audiences(role)
    doc_titles = {r["doc_id"]: r["title"] for r in db.execute(
        "SELECT doc_id, title FROM kb_docs WHERE status='active' AND audience IN (%s)" % ",".join("?" * len(aud)),
        tuple(aud)).fetchall()}
    for row in _visible_clauses(db, role):
        title, text = row["title"], row["text"]
        score = 0
        doc_title = doc_titles.get(row["doc_id"], "")
        if doc_title and (doc_title in (query or "") or any(
                doc_title[i:i + 4] in (query or "") for i in range(0, max(1, len(doc_title) - 3)))):
            score += 10
        for g in grams:
            score += 3 * title.count(g) + text.count(g)
        for k in keys:
            score += 6 * title.lower().count(k.lower()) + 4 * text.lower().count(k.lower())
        if want_doc and row["doc_id"] == want_doc:
            score += 5 if score else 2
        if m_clause and row["clause_no"] == m_clause.group(1):
            score += 8
        if score > 0:
            scored.append((score, row))
    scored.sort(key=lambda x: (-x[0], x[1]["doc_id"], x[1]["clause_no"]))
    return [_citation(r) for _, r in scored[:max(1, int(limit))]]


def get_clause(db, role: str, doc_id: str, clause_no: str):
    aud = visible_audiences(role)
    row = db.execute(
        "SELECT doc_id, version, clause_no, title, text FROM kb_clauses "
        "WHERE status='active' AND audience IN (%s) AND doc_id=? AND clause_no=?" % ",".join("?" * len(aud)),
        (*aud, doc_id, clause_no)).fetchone()
    return _citation(row) if row else None


def list_docs(db, role: str) -> list:
    aud = visible_audiences(role)
    rows = db.execute(
        "SELECT d.doc_id, d.version, d.title, d.status, d.audience, "
        "(SELECT COUNT(*) FROM kb_clauses c WHERE c.doc_id=d.doc_id AND c.version=d.version) AS clause_count "
        "FROM kb_docs d WHERE d.status='active' AND d.audience IN (%s) ORDER BY d.doc_id" % ",".join("?" * len(aud)),
        aud).fetchall()
    return [dict(r) for r in rows]


def get_doc(db, role: str, doc_id: str) -> dict:
    """返回 {"doc","clauses"}；现行版本对当前角色不可见 → FORBIDDEN_ROLE；不存在或仅有停用版本 → NOT_FOUND。"""
    row = db.execute("SELECT doc_id, version, title, status, audience FROM kb_docs WHERE status='active' AND doc_id=?",
                     (doc_id,)).fetchone()
    if row is not None and row["audience"] not in visible_audiences(role):
        raise ApiError("FORBIDDEN_ROLE", "当前身份无权查阅这份制度。", "请切换到生产主管身份后再查看。",
                       audit={"action": "access_denied", "object_type": "kb", "object_id": doc_id,
                              "summary": "无权查阅制度 " + doc_id, "result": "denied"})
    if row is None:
        raise ApiError("NOT_FOUND", "没有找到这份现行制度。", "请回到制度列表选择可查阅的文件。")
    clauses = [{"clause_no": c["clause_no"], "title": c["title"], "text": c["text"],
                "label": _label(c["doc_id"], c["version"], c["clause_no"])}
               for c in _visible_clauses(db, role, doc_id)]
    doc = dict(row)
    doc["clause_count"] = len(clauses)
    return {"doc": doc, "clauses": clauses}
