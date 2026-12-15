"""三表离线清洗导入：原件只读打开，全过程一个事务。"""
import hashlib
import json
import re
import zipfile
from datetime import date, datetime

import openpyxl

from . import settings
from .core import now_iso

MES_FILE = "01_产线日报与日历/产线日报与应报日历.xlsx"
ERP_FILE = "05_ERP工单与交期/ERP工单计划.xlsx"
OA_FILE = "06_OA审核与发布/OA流程配置.xlsx"
LINE_MAP = {"A线": "A", "B线": "B"}
STATUS_MAP = {"已审核": "approved", "待审核": "submitted"}
QTY_FIELDS = ("planned_qty", "completed_qty", "inspected_qty", "qualified_qty")


def _sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_sheet(path, sheet):
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        rows = list(wb[sheet].iter_rows(values_only=True))
    finally:
        wb.close()
    header = [str(c).strip() for c in rows[0]]
    return header, rows[1:]


def _norm_date(value):
    """返回 (YYYY-MM-DD | None, 是否为斜杠文本)。"""
    if isinstance(value, datetime):
        return value.date().isoformat(), False
    if isinstance(value, date):
        return value.isoformat(), False
    if isinstance(value, str):
        text = value.strip()
        m = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", text)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), "/" in text
            except ValueError:
                return None, False
    return None, False


def _raw_cell(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _to_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def parse_docx_clauses(path):
    """用标准库解析 docx：标题段落「1.1  名称」为条款，其后正文归入该条款。"""
    xml = zipfile.ZipFile(str(path)).read("word/document.xml").decode("utf-8")
    clauses, current = [], None
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para)).strip()
        if not text:
            continue
        text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
        m = re.fullmatch(r"(\d+\.\d+)\s+(.+)", text)
        if m and ("<w:pStyle" in para or len(text) <= 20):
            current = {"clause_no": m.group(1), "title": m.group(2).strip(), "text": ""}
            clauses.append(current)
        elif current is not None:
            current["text"] = (current["text"] + text) if current["text"] else text
    return clauses


def run_import(db) -> dict:
    raw = settings.raw_dir()
    ts = now_iso()
    sources = [{"file": p.relative_to(raw).as_posix(), "sha256": _sha256_file(p)}
               for p in sorted(raw.rglob("*")) if p.is_file() and not p.name.startswith(".")]
    db.execute("BEGIN IMMEDIATE")
    try:
        # ---- 应报日历 ----
        _, cal_rows = _read_sheet(raw / MES_FILE, "应报日历")
        cal = {}
        for r in cal_rows:
            d, _ = _norm_date(r[0])
            line = LINE_MAP.get(str(r[1]).strip(), str(r[1]).strip())
            required = r[2] is True or str(r[2]).strip().lower() in ("true", "1", "是")
            cal[(d, line)] = required
            db.execute("INSERT INTO calendar (date, line_id, required) VALUES (?,?,?)", (d, line, 1 if required else 0))

        # ---- MES 日报 ----
        header, mes_rows = _read_sheet(raw / MES_FILE, "产线日报")
        seen, clean, duplicate_rows = {}, [], []
        norm = {"line_id": 0, "status": 0, "date_text": 0}
        for idx, r in enumerate(mes_rows, start=2):
            cells = [_raw_cell(c) for c in r]
            row_json = json.dumps(dict(zip(header, cells)), ensure_ascii=False)
            digest = hashlib.sha256(row_json.encode("utf-8")).hexdigest()
            rec = dict(zip(header, r))
            rid = None if rec.get("report_id") is None else str(rec.get("report_id")).strip()
            is_dup = digest in seen
            db.execute("INSERT INTO mes_raw (raw_row, row_json, row_sha256, is_duplicate, report_id) VALUES (?,?,?,?,?)",
                       (idx, row_json, digest, 1 if is_dup else 0, rid))
            if is_dup:
                duplicate_rows.append({"raw_row": idx, "report_id": rid, "first_row": seen[digest]})
                continue
            seen[digest] = idx
            d, slash = _norm_date(rec.get("date"))
            if slash:
                norm["date_text"] += 1
            line_raw = "" if rec.get("line_id") is None else str(rec.get("line_id")).strip()
            if line_raw in LINE_MAP:
                norm["line_id"] += 1
            line = LINE_MAP.get(line_raw, line_raw)
            status_raw = "" if rec.get("status") is None else str(rec.get("status")).strip()
            if status_raw in STATUS_MAP:
                norm["status"] += 1
            status = STATUS_MAP.get(status_raw, status_raw)
            clean.append({"raw_row": idx, "report_id": rid, "date": d, "line_id": line, "status": status,
                          "note": "" if rec.get("note") is None else str(rec.get("note")),
                          **{k: _to_int(rec.get(k)) for k in QTY_FIELDS}})

        by_key, conflicts, pending_review, zero_kept = {}, [], [], []
        for c in clean:
            by_key.setdefault((c["date"], c["line_id"]), []).append(c)
        inserted = 0
        for (d, line), items in by_key.items():
            flag = "none"
            if len(items) > 1:
                flag = "pending_review"
                conflicts.append({"date": d, "line_id": line, "raw_rows": [i["raw_row"] for i in items]})
            c = items[0]
            expected = f"WX-{line}-{(d or '').replace('-', '')}"
            reasons = []
            if d is None or line not in ("A", "B") or any(c[k] is None for k in QTY_FIELDS):
                reasons.append("必填项空缺")
            if c["report_id"] != expected:
                reasons.append("编号与日期产线不符")
            if c["status"] not in ("approved", "submitted"):
                reasons.append("状态取值无法识别")
            if d is not None and not cal.get((d, line), False):
                reasons.append("非应报日记录")
            if reasons:
                flag = "pending_review"
            if flag != "none":
                pending_review.append({"raw_row": c["raw_row"], "report_id": c["report_id"],
                                       "reasons": reasons or ["同键内容不一致"]})
            if d is None or line not in ("A", "B") or not c["report_id"]:
                continue
            if all(c[k] == 0 for k in QTY_FIELDS):
                zero_kept.append(c["report_id"])
            status = c["status"] if c["status"] in ("approved", "submitted") else "submitted"
            db.execute(
                "INSERT INTO daily_reports (report_id, date, line_id, planned_qty, completed_qty, inspected_qty,"
                " qualified_qty, note, status, review_flag, revision, source, created_by, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,1,'mes_import',NULL,?)",
                (c["report_id"], d, line, c["planned_qty"], c["completed_qty"], c["inspected_qty"],
                 c["qualified_qty"], c["note"], status, flag, ts))
            inserted += 1

        # ---- 日历基线快照 ----
        approved = submitted = 0
        submitted_list, missing_list = [], []
        required_keys = sorted(k for k, v in cal.items() if v)
        for d, line in required_keys:
            row = db.execute("SELECT report_id, status, review_flag FROM daily_reports WHERE date=? AND line_id=?",
                             (d, line)).fetchone()
            if row is None:
                missing_list.append({"date": d, "line_id": line})
            elif row["status"] == "approved" and row["review_flag"] == "none":
                approved += 1
            else:
                submitted += 1
                submitted_list.append({"report_id": row["report_id"], "date": d, "line_id": line})

        # ---- ERP 工单 ----
        eh, erp_rows = _read_sheet(raw / ERP_FILE, "工单计划")
        erp_active = erp_cancelled = 0
        for r in erp_rows:
            rec = dict(zip(eh, r))
            d, _ = _norm_date(rec.get("due_date"))
            status = str(rec.get("status")).strip()
            erp_active += status == "active"
            erp_cancelled += status == "cancelled"
            db.execute("INSERT INTO erp_orders (order_id, line_id, due_date, order_qty, status) VALUES (?,?,?,?,?)",
                       (str(rec.get("order_id")).strip(), LINE_MAP.get(str(rec.get("line_id")).strip(),
                                                                        str(rec.get("line_id")).strip()),
                        d, _to_int(rec.get("order_qty")) or 0, status))

        # ---- OA 路由 ----
        oh, oa_rows = _read_sheet(raw / OA_FILE, "流程路由")
        oa_count = 0
        for r in oa_rows:
            rec = dict(zip(oh, r))
            if not rec.get("action"):
                continue
            db.execute("INSERT OR IGNORE INTO oa_routes (action, actor_role, object_type) VALUES (?,?,?)",
                       (str(rec["action"]).strip(), str(rec["actor_role"]).strip(), str(rec["object_type"]).strip()))
            oa_count += 1

        # ---- 制度 ----
        kb_report = []
        kb_base = settings.ROOT_DIR / settings.KB_MANIFEST["base_dir"]
        if not kb_base.exists():
            kb_base = raw / "03_制度知识库"
        for doc in settings.KB_MANIFEST["docs"]:
            path = kb_base / doc["file"]
            db.execute("INSERT INTO kb_docs (doc_id, version, title, status, audience, file, sha256) VALUES (?,?,?,?,?,?,?)",
                       (doc["doc_id"], doc["version"], doc["title"], doc["status"], doc["audience"], doc["file"],
                        _sha256_file(path)))
            if doc["status"] == "active":  # 停用版本不入条款表、不入检索
                for cl in parse_docx_clauses(path):
                    db.execute("INSERT INTO kb_clauses (doc_id, version, clause_no, title, text, status, audience)"
                               " VALUES (?,?,?,?,?,?,?)", (doc["doc_id"], doc["version"], cl["clause_no"], cl["title"],
                                                           cl["text"], doc["status"], doc["audience"]))
            kb_report.append({"doc_id": doc["doc_id"], "version": doc["version"], "status": doc["status"]})

        report = {
            "imported_at": ts, "sources": sources,
            "mes": {"raw_rows": len(mes_rows), "exact_duplicates_removed": len(duplicate_rows),
                    "clean_rows": len(clean), "normalized": norm, "duplicate_rows": duplicate_rows,
                    "conflicts": conflicts, "pending_review": pending_review, "zero_value_kept": zero_kept},
            "calendar": {"rows": len(cal_rows), "required": len(required_keys), "approved": approved,
                         "submitted": submitted, "missing": len(missing_list), "submitted_list": submitted_list,
                         "missing_list": missing_list},
            "erp": {"rows": len(erp_rows), "active": erp_active, "cancelled": erp_cancelled},
            "oa_routes": oa_count, "kb": kb_report,
            "rules": ["完全重复行保留一条", "产线与状态取值归一", "日期统一 YYYY-MM-DD", "日期+产线唯一性检查", "缺报不补零"],
        }
        db.execute("INSERT INTO import_batches (imported_at, sources_json, report_json) VALUES (?,?,?)",
                   (ts, json.dumps(sources, ensure_ascii=False), json.dumps(report, ensure_ascii=False)))
        db.execute("INSERT INTO audit_log (ts, request_id, trace_id, identity_id, role, line_id, action, object_type,"
                   " object_id, result, code, summary, client_ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (ts, "req_import", None, "system", None, None, "data_import", "import_batch", "1", "success", None,
                    f"首次清洗导入：日报 {inserted} 条，工单 {len(erp_rows)} 张，OA 路由 {oa_count} 条", ""))
        db.execute("COMMIT")
        return report
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


# ---------------- 增量导入 ----------------
def incremental(db, apply: bool) -> dict:
    """重新读取原件目录，只合并新增内容：新的应报日、新的日报、新的或有变化的 ERP 工单。
    本系统里已有的日报一律不覆盖（只列出供人工核对）。制度按清单载入新登记的版本、同步状态变化
    （如旧版停用），已载入版本的正文不覆盖。流程路由不在增量范围。
    在调用方的事务里执行；apply 为假时只统计、不写库。"""
    raw = settings.raw_dir()
    ts = now_iso()
    sources = [{"file": p.relative_to(raw).as_posix(), "sha256": _sha256_file(p)}
               for p in sorted(raw.rglob("*")) if p.is_file() and not p.name.startswith(".")]

    # ---- 应报日历：只加新日期，已有日期不改 ----
    cal = {(r["date"], r["line_id"]): bool(r["required"]) for r in db.execute("SELECT * FROM calendar")}
    _, cal_rows = _read_sheet(raw / MES_FILE, "应报日历")
    cal_new, cal_changed = [], []
    for r in cal_rows:
        d, _ = _norm_date(r[0])
        line = LINE_MAP.get(str(r[1]).strip(), str(r[1]).strip())
        required = r[2] is True or str(r[2]).strip().lower() in ("true", "1", "是")
        if d is None or line not in ("A", "B"):
            continue
        if (d, line) not in cal:
            cal[(d, line)] = required
            cal_new.append((d, line, required))
        elif cal[(d, line)] != required:
            cal_changed.append({"date": d, "line_id": line})

    # ---- 日报：按整行内容识别新行，再按「日期 + 产线」判断是不是新日报 ----
    known = {r[0] for r in db.execute("SELECT row_sha256 FROM mes_raw")}
    existing = {(r["date"], r["line_id"]): r for r in db.execute("SELECT * FROM daily_reports")}
    header, mes_rows = _read_sheet(raw / MES_FILE, "产线日报")
    new_raw, by_key = [], {}
    for idx, r in enumerate(mes_rows, start=2):
        if all(c is None for c in r):
            continue
        cells = [_raw_cell(c) for c in r]
        row_json = json.dumps(dict(zip(header, cells)), ensure_ascii=False)
        digest = hashlib.sha256(row_json.encode("utf-8")).hexdigest()
        if digest in known:
            continue
        known.add(digest)
        rec = dict(zip(header, r))
        rid = None if rec.get("report_id") is None else str(rec.get("report_id")).strip()
        new_raw.append(idx)
        d, _ = _norm_date(rec.get("date"))
        line_raw = "" if rec.get("line_id") is None else str(rec.get("line_id")).strip()
        status_raw = "" if rec.get("status") is None else str(rec.get("status")).strip()
        c = {"raw": (row_json, digest, rid), "file_row": idx, "report_id": rid, "date": d, "line_id": LINE_MAP.get(line_raw, line_raw),
             "status": STATUS_MAP.get(status_raw, status_raw),
             "note": "" if rec.get("note") is None else str(rec.get("note")),
             **{k: _to_int(rec.get(k)) for k in QTY_FIELDS}}
        by_key.setdefault((c["date"], c["line_id"]), []).append(c)

    inserted, pending_review, kept, invalid, raw_keep = [], [], [], [], []
    for (d, line), items in by_key.items():
        c = items[0]
        if d is None or line not in ("A", "B") or not c["report_id"]:
            invalid.append({"file_row": c["file_row"], "report_id": c["report_id"]})
            continue
        if (d, line) in existing:  # 系统里已有这一天的日报：不覆盖，只提示
            old = existing[(d, line)]
            kept.append({"file_row": c["file_row"], "report_id": old["report_id"], "date": d, "line_id": line,
                         "differs": any(old[k] != c[k] for k in QTY_FIELDS)})
            continue
        reasons = []
        if len(items) > 1:
            reasons.append("同键内容不一致")
        if any(c[k] is None for k in QTY_FIELDS):
            reasons.append("必填项空缺")
        if c["report_id"] != f"WX-{line}-{d.replace('-', '')}":
            reasons.append("编号与日期产线不符")
        if c["status"] not in ("approved", "submitted"):
            reasons.append("状态取值无法识别")
        if not cal.get((d, line), False):
            reasons.append("非应报日记录")
        if db.execute("SELECT 1 FROM daily_reports WHERE report_id=?", (c["report_id"],)).fetchone():
            invalid.append({"file_row": c["file_row"], "report_id": c["report_id"]})
            continue
        if reasons:
            pending_review.append({"file_row": c["file_row"], "report_id": c["report_id"], "reasons": reasons})
        inserted.append({"report_id": c["report_id"], "date": d, "line_id": line})
        raw_keep += [i["raw"] for i in items]  # 只给真正导入的日报留原始行；没导入的行下次仍会被提示
        if apply:
            db.execute(
                "INSERT INTO daily_reports (report_id, date, line_id, planned_qty, completed_qty, inspected_qty,"
                " qualified_qty, note, status, review_flag, revision, source, created_by, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,1,'mes_import',NULL,?)",
                (c["report_id"], d, line, c["planned_qty"], c["completed_qty"], c["inspected_qty"], c["qualified_qty"],
                 c["note"], c["status"] if c["status"] in ("approved", "submitted") else "submitted",
                 "pending_review" if reasons else "none", ts))

    # ---- ERP 工单：ERP 是工单的唯一来源，新单加入、已有工单按原件更新 ----
    eh, erp_rows = _read_sheet(raw / ERP_FILE, "工单计划")
    erp_new, erp_updated = [], []
    for r in erp_rows:
        rec = dict(zip(eh, r))
        if rec.get("order_id") is None:
            continue
        oid = str(rec.get("order_id")).strip()
        d, _ = _norm_date(rec.get("due_date"))
        line = LINE_MAP.get(str(rec.get("line_id")).strip(), str(rec.get("line_id")).strip())
        if d is None:  # 交期读不出来的工单不导入
            continue
        row = (line, d, _to_int(rec.get("order_qty")) or 0, str(rec.get("status")).strip())
        old = db.execute("SELECT line_id, due_date, order_qty, status FROM erp_orders WHERE order_id=?", (oid,)).fetchone()
        if old is None:
            erp_new.append(oid)
            if apply:
                db.execute("INSERT INTO erp_orders (line_id, due_date, order_qty, status, order_id) VALUES (?,?,?,?,?)",
                           row + (oid,))
        elif tuple(old) != row:
            erp_updated.append(oid)
            if apply:
                db.execute("UPDATE erp_orders SET line_id=?, due_date=?, order_qty=?, status=? WHERE order_id=?",
                           row + (oid,))

    # ---- 制度：清单里新登记的版本载入；状态、可见范围变化同步；已载入版本的正文不覆盖 ----
    manifest = settings.kb_manifest()
    kb_base = raw / "03_制度知识库"
    if not kb_base.exists():
        kb_base = settings.ROOT_DIR / manifest["base_dir"]
    have = {(r["doc_id"], r["version"]): r for r in db.execute("SELECT * FROM kb_docs")}
    active_n = {}
    for doc in manifest["docs"]:
        if doc.get("status") == "active":
            active_n[doc["doc_id"]] = active_n.get(doc["doc_id"], 0) + 1
    kb_new, kb_changed, kb_ignored, kb_skipped = [], [], [], []
    for doc in manifest["docs"]:
        item = {"doc_id": doc["doc_id"], "version": doc["version"]}
        old = have.get((doc["doc_id"], doc["version"]))
        path = kb_base / doc["file"]
        same = old is not None and (old["status"], old["audience"], old["title"]) == (
            doc["status"], doc["audience"], doc["title"])
        if same:
            if path.is_file() and _sha256_file(path) != old["sha256"]:
                kb_ignored.append({**item, "reason": "文件内容有变化但版本号没变，没有载入；确需生效请登记为新版本"})
            continue
        if doc["status"] not in ("active", "retired") or doc["audience"] not in ("all", "supervisor", "none"):
            kb_skipped.append({**item, "reason": "状态或可见范围的取值不认识"})
            continue
        if active_n.get(doc["doc_id"], 0) > 1:
            kb_skipped.append({**item, "reason": "清单里同一份制度有多个现行版本，请先把旧版本的状态改为 retired"})
            continue
        clauses = []
        if doc["status"] == "active" and (old is None or old["status"] != "active"):
            if not path.is_file():
                kb_skipped.append({**item, "reason": "找不到制度文件"})
                continue
            clauses = parse_docx_clauses(path)
            if not clauses:
                kb_skipped.append({**item, "reason": "文件里没有读到任何条款"})
                continue
        if old is None:
            if not path.is_file():
                kb_skipped.append({**item, "reason": "找不到制度文件"})
                continue
            kb_new.append({**item, "status": doc["status"], "clauses": len(clauses)})
            if apply:
                db.execute("INSERT INTO kb_docs (doc_id, version, title, status, audience, file, sha256)"
                           " VALUES (?,?,?,?,?,?,?)", (doc["doc_id"], doc["version"], doc["title"], doc["status"],
                                                       doc["audience"], doc["file"], _sha256_file(path)))
        else:
            kb_changed.append({**item, "from": old["status"], "to": doc["status"]})
            if apply:
                db.execute("UPDATE kb_docs SET title=?, status=?, audience=? WHERE doc_id=? AND version=?",
                           (doc["title"], doc["status"], doc["audience"], doc["doc_id"], doc["version"]))
                if doc["status"] != "active":  # 停用版本不留在条款表里，不再进入检索
                    db.execute("DELETE FROM kb_clauses WHERE doc_id=? AND version=?", (doc["doc_id"], doc["version"]))
                else:
                    db.execute("UPDATE kb_clauses SET status=?, audience=? WHERE doc_id=? AND version=?",
                               (doc["status"], doc["audience"], doc["doc_id"], doc["version"]))
        if apply:
            for cl in clauses:
                db.execute("INSERT INTO kb_clauses (doc_id, version, clause_no, title, text, status, audience)"
                           " VALUES (?,?,?,?,?,?,?)", (doc["doc_id"], doc["version"], cl["clause_no"], cl["title"],
                                                       cl["text"], doc["status"], doc["audience"]))

    changes = len(cal_new) + len(inserted) + len(erp_new) + len(erp_updated) + len(kb_new) + len(kb_changed)
    dates = [i["date"] for i in inserted] + [d for d, _, _ in cal_new]
    beyond = sum(1 for i in inserted if i["date"] > settings.CUTOFF)
    report = {
        "type": "incremental", "imported_at": ts, "applied": bool(apply and changes), "changes": changes,
        "calendar": {"new": len(cal_new), "changed_ignored": cal_changed},
        "mes": {"file_rows": len(mes_rows), "new_rows": len(new_raw), "inserted": inserted,
                "pending_review": pending_review, "existing_kept": kept, "invalid_skipped": invalid},
        "erp": {"new": erp_new, "updated": erp_updated},
        "kb": {"new": kb_new, "status_changed": kb_changed, "changed_ignored": kb_ignored, "skipped": kb_skipped},
        "cutoff_date": settings.CUTOFF, "max_date": max(dates) if dates else None, "beyond_cutoff": beyond,
        "hint": (f"有 {beyond} 条日报晚于统计截止日 {settings.CUTOFF}，暂不计入报表；把环境变量 WX_CUTOFF 改为新的截止日并重启服务后生效。"
                 if beyond else None),
    }
    if apply and changes:
        for d, line, required in cal_new:
            db.execute("INSERT INTO calendar (date, line_id, required) VALUES (?,?,?)", (d, line, 1 if required else 0))
        for row_json, digest, rid in raw_keep:
            db.execute("INSERT INTO mes_raw (row_json, row_sha256, is_duplicate, report_id) VALUES (?,?,0,?)",
                       (row_json, digest, rid))
        db.execute("INSERT INTO import_batches (imported_at, sources_json, report_json) VALUES (?,?,?)",
                   (ts, json.dumps(sources, ensure_ascii=False), json.dumps(report, ensure_ascii=False)))
    return report
