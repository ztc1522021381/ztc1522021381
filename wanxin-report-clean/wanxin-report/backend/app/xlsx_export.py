"""把报表、日报列表、办理记录导出成带格式的 Excel 文件（.xlsx）。

只负责排版：数据由各接口按原有权限取好后传进来，这里不查库、不做权限判断。
版式约定：第一行大标题，其下几行说明，然后是一张或几张带表头底色和边框的表；数量用千分位，
列宽按内容自动估算，横向打印时缩到一页宽。
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from starlette.responses import Response

from . import core

FONT = "微软雅黑"
_THIN = Side(style="thin", color="C9D3E0")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = PatternFill("solid", fgColor="E6EEF8")
_ZEBRA_FILL = PatternFill("solid", fgColor="F7F9FC")
_TONE = {"muted": "5B6677", "warn": "A15C00", "ok": "1B7F3B", "ink": "1F2733"}

STATUS_TEXT = {"draft": "草稿", "submitted": "已提交待审", "returned": "退回待改", "approved": "审核通过", "published": "已签发"}
ACTION_TEXT = {"submit": "提交", "resubmit": "修订重提", "approve": "审核通过", "return": "退回", "publish": "签发"}
RESULT_TEXT = {"success": "成功", "denied": "已拒绝", "invalid_state": "状态不符", "duplicate": "重复操作",
               "blocked": "已拦截", "failed": "失败"}
OBJECT_TEXT = {"daily": "日报", "weekly": "周报", "monthly": "月报"}
SOURCE_TEXT = {"mes_import": "首次导入", "chat": "对话补报", "form": "表单填报"}
SCOPE_TEXT = {"ALL": "两线合计", "A": "A 线", "B": "B 线"}
TYPE_TEXT = {"weekly": "周报", "monthly": "月报"}


def _width(value) -> int:
    """估算显示宽度：汉字等宽字符按 2 算。"""
    text = f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else str(value if value is not None else "")
    return max((sum(2 if ord(ch) > 0x2E7F else 1 for ch in line) for line in text.split("\n")), default=0)


def _put(cell, value) -> None:
    cell.value = value
    if isinstance(value, str) and value[:1] in "=+-@":  # 用户填的备注、理由不能被当成公式执行
        cell.data_type = "s"


def _time(value) -> str:
    """接口里的时间是带 +08:00 的 ISO 写法，表里显示成 2026-12-12 13:31:21。"""
    text = str(value or "")
    return text[:19].replace("T", " ") if len(text) >= 19 else text


def _rate(rate) -> str:
    return (rate or {}).get("text") or "—" if isinstance(rate, dict) else "—"


def build(sheet_name: str, title: str, lines: list, sections: list, *, list_mode: bool = False) -> bytes:
    """lines: [(文字, 色调)]；sections: [(小标题或 None, 表头, 行)]。list_mode 时冻结表头并开启筛选。"""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    ncols = max([8] + [len(header) for _, header, _ in sections])
    widths = [0] * ncols
    row = 1

    def banner(text, font, height=None):
        nonlocal row
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
        cell = ws.cell(row=row, column=1)
        _put(cell, text)
        cell.font = font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if height:
            ws.row_dimensions[row].height = height
        row += 1

    banner(title, Font(name=FONT, size=16, bold=True, color=_TONE["ink"]), 30)
    for text, tone in lines:
        banner(text, Font(name=FONT, size=10, bold=(tone in ("warn", "ok")), color=_TONE.get(tone, _TONE["muted"])),
               18 * (1 + _width(text) // 150))
    row += 1

    for heading, header, rows in sections:
        if heading:
            banner(heading, Font(name=FONT, size=12, bold=True, color="005FB8"), 22)
        head_row = row
        for c, name in enumerate(header, 1):
            cell = ws.cell(row=row, column=c, value=name)
            cell.font = Font(name=FONT, size=10, bold=True, color=_TONE["ink"])
            cell.fill, cell.border = _HEAD_FILL, _BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            widths[c - 1] = max(widths[c - 1], _width(name))
        ws.row_dimensions[row].height = 22
        row += 1
        for i, values in enumerate(rows):
            for c, value in enumerate(values, 1):
                cell = ws.cell(row=row, column=c)
                _put(cell, "" if value is None else value)
                cell.font = Font(name=FONT, size=10, color=_TONE["ink"])
                cell.border = _BORDER
                number = isinstance(value, (int, float)) and not isinstance(value, bool)
                if number:
                    cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right" if number or (isinstance(value, str) and value.endswith("%")) else "left",
                                           vertical="center", wrap_text=True)
                if list_mode and i % 2 == 1:
                    cell.fill = _ZEBRA_FILL
                widths[c - 1] = max(widths[c - 1], min(_width(value), 46))
            row += 1
        if not rows:
            banner("（没有记录）", Font(name=FONT, size=10, color=_TONE["muted"]))
        if list_mode:
            ws.freeze_panes = ws.cell(row=head_row + 1, column=1)
            if rows:
                ws.auto_filter.ref = f"A{head_row}:{get_column_letter(len(header))}{row - 1}"
            ws.print_title_rows = f"{head_row}:{head_row}"
        row += 1

    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = max(11, min(width + 3, 50))
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "第 &P 页，共 &N 页"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def response(data: bytes, name: str) -> Response:
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _foot(ctx) -> tuple:
    return (f"导出时间：{_time(core.now_iso())}　导出人：{getattr(ctx, 'name', '') or ''}", "muted")


def report(ctx, snap: dict, meta: dict | None = None) -> bytes:
    """周报或月报。meta 为正式版信息；没有则按预览标注。"""
    kind = TYPE_TEXT.get(snap.get("type"), "报表")
    scope = SCOPE_TEXT.get(snap.get("scope"), str(snap.get("scope") or ""))
    erp, mes, cov = snap.get("erp") or {}, snap.get("mes") or {}, snap.get("coverage") or {}
    lines = []
    if meta:
        lines.append((f"正式版 {meta.get('version', '')}　报表编号：{meta.get('report_no', '')}　发布人：{meta.get('publisher_name') or meta.get('publisher_id') or '—'}"
                      f"　发布时间：{_time(meta.get('published_at'))}　办理记录：{meta.get('oa_record_id') or '—'}", "ok"))
    else:
        lines.append(("预览，未签发。数字仅供核对，签发后才是正式版。", "warn"))
    lines.append((f"范围：{scope}　统计周期：{snap.get('period_start')} 至 {snap.get('period_end')}　统计截止日：{snap.get('cutoff_date') or '—'}", "muted"))
    if snap.get("partial"):
        lines.append((f"本期为部分数据：应报 {cov.get('required', '—')} 份，已通过 {cov.get('approved', '—')} 份。汇总只含已通过审核的日报。", "warn"))
    sections = [
        ("ERP 工单计划（按交期）", ["在期有效工单数（张）", "订单数量合计（件）"], [[erp.get("active_due_orders"), erp.get("order_qty")]]),
        ("MES 生产实绩（已通过审核的日报）", ["计划量（件）", "完工量（件）", "检验量（件）", "合格量（件）", "计划完成率", "检验合格率"],
         [[mes.get("planned_qty"), mes.get("completed_qty"), mes.get("inspected_qty"), mes.get("qualified_qty"),
           _rate(mes.get("plan_completion_rate")), _rate(mes.get("inspection_pass_rate"))]]),
        ("覆盖情况", ["应报（份）", "已通过（份）", "未报（份）", "未通过（份）"],
         [[cov.get("required"), cov.get("approved"), cov.get("missing"), cov.get("not_approved")]]),
    ]
    by_line = snap.get("by_line") if isinstance(snap.get("by_line"), list) else []
    if by_line:
        rows = []
        for item in by_line:
            e, m, c = item.get("erp") or {}, item.get("mes") or {}, item.get("coverage") or {}
            rows.append([SCOPE_TEXT.get(item.get("scope"), item.get("scope")), e.get("active_due_orders"), e.get("order_qty"),
                         m.get("planned_qty"), m.get("completed_qty"), m.get("inspected_qty"), m.get("qualified_qty"),
                         _rate(m.get("plan_completion_rate")), _rate(m.get("inspection_pass_rate")),
                         f"{c.get('approved', '—')} / {c.get('required', '—')}"])
        sections.append(("分线明细", ["范围", "ERP 工单数", "ERP 订单量", "计划量", "完工量", "检验量", "合格量", "计划完成率", "检验合格率", "已通过 / 应报"], rows))
    missing = cov.get("missing_items") if isinstance(cov.get("missing_items"), list) else []
    if missing:
        sections.append(("未报清单", ["日期", "产线"], [[x.get("date"), f"{x.get('line_id')} 线"] for x in missing]))
    pending = cov.get("not_approved_items") if isinstance(cov.get("not_approved_items"), list) else []
    if pending:
        sections.append(("未通过清单", ["日报编号", "日期", "产线", "状态"],
                         [[x.get("report_id"), x.get("date"), f"{x.get('line_id')} 线", STATUS_TEXT.get(x.get("status"), x.get("status"))] for x in pending]))
    orders = erp.get("order_ids") if isinstance(erp.get("order_ids"), list) else []
    reports = mes.get("report_ids") if isinstance(mes.get("report_ids"), list) else []
    lines.append(("ERP 与 MES 分开列示，不混算。", "muted"))
    src = snap.get("sources") or {}
    if src.get("policy"):
        lines.append((f"口径依据：{src['policy']}", "muted"))
    if orders:
        lines.append((f"到期工单（{len(orders)} 张）：" + "、".join(map(str, orders)), "muted"))
    if reports:
        lines.append((f"纳入的日报（{len(reports)} 份）：" + "、".join(map(str, reports)), "muted"))
    if snap.get("snapshot_sha256") or (meta or {}).get("snapshot_sha256"):
        lines.append((f"快照校验值：{(meta or {}).get('snapshot_sha256') or snap.get('snapshot_sha256')}", "muted"))
    lines.append(_foot(ctx))
    title = f"万新电气生产运营{kind}（{snap.get('period_start')} 至 {snap.get('period_end')}，{scope}）"
    return build(kind, title, lines, sections)


def dailies(ctx, items: list, query: dict) -> bytes:
    cond = [f"日期 {query.get('date_from') or '最早'} 至 {query.get('date_to') or '最新'}"]
    if query.get("line"):
        cond.append(f"产线 {query['line']} 线")
    if query.get("status"):
        cond.append("状态 " + STATUS_TEXT.get(query["status"], query["status"]))
    rows = [[d.get("report_id"), d.get("date"), f"{d.get('line_id')} 线", d.get("planned_qty"), d.get("completed_qty"),
             d.get("inspected_qty"), d.get("qualified_qty"), _rate(d.get("plan_completion_rate")), _rate(d.get("inspection_pass_rate")),
             d.get("status_text") or STATUS_TEXT.get(d.get("status"), d.get("status")), SOURCE_TEXT.get(d.get("source"), d.get("source") or ""),
             _time(d.get("submitted_at")), _time(d.get("reviewed_at")), d.get("note") or "", d.get("return_reason") or ""] for d in items]
    header = ["日报编号", "日期", "产线", "计划量", "完工量", "检验量", "合格量", "计划完成率", "检验合格率", "状态", "来源", "提交时间", "审核时间", "备注", "退回理由"]
    lines = [("筛选条件：" + "；".join(cond) + f"。共 {len(items)} 条。", "muted"), _foot(ctx)]
    return build("日报列表", "万新电气产线日报列表", lines, [(None, header, rows)], list_mode=True)


def oa(ctx, items: list) -> bytes:
    def change(r):
        a, b = r.get("from_status"), r.get("to_status")
        if r.get("report_version"):
            return f"签发 {r['report_version']}"
        return " → ".join(STATUS_TEXT.get(x, x) for x in (a, b) if x) or "—"

    def actor(r):
        role = core.ROLE_TEXT.get(r.get("actor_role"), r.get("actor_role") or "")
        return f"{r['actor_line']} 线{role}" if r.get("actor_line") else role

    rows = [[_time(r.get("created_at")), r.get("oa_id"), ACTION_TEXT.get(r.get("action"), r.get("action")), actor(r),
             OBJECT_TEXT.get(r.get("object_type"), r.get("object_type")), r.get("object_id"), change(r),
             RESULT_TEXT.get(r.get("result"), r.get("result")), "是" if r.get("effective") else "否",
             r.get("message") or "", r.get("reason") or ""] for r in items]
    header = ["时间", "办理编号", "动作", "办理人", "对象", "对象编号", "状态变化", "结果", "是否生效", "说明", "理由"]
    lines = [(f"办理记录只增不改。共 {len(items)} 条，按时间从新到旧。", "muted"), _foot(ctx)]
    return build("办理记录", "万新电气办理记录", lines, [(None, header, rows)], list_mode=True)
