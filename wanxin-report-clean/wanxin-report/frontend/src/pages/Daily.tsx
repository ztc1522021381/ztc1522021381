// 日报页：填报员看本线日报并填报 / 提交 / 修订重提；主管审核两条线的日报（契约第 6 章）。
import { useCallback, useState } from 'react';
import { Plus, RefreshCw } from 'lucide-react';
import { api, itemsOf } from '../api';
import type { DailyActionDone, DailyReport, Trace } from '../api';
import { useApp } from '../app-context';
import { ExportButton } from '../components/ExportButton';
import { Button, Card, Empty, ErrorState, Loading, Notice, PageHeader, Pager, SOURCE_TEXT, StatusBadge, TableWrap, cx, fmtNum, inputCls, rateText, useAsync } from '../ui';
import { TraceFold } from '../components/TraceTimeline';
import { ActionFlow } from './daily/ActionFlow';
import type { DailyAction } from './daily/ActionFlow';
import { CalendarPanel } from './daily/CalendarPanel';
import { DailyForm } from './daily/DailyForm';
import { DetailModal } from './daily/DetailModal';
import { CUTOFF, DATA_START, daysBeforeCutoff } from './daily/dates';

const PAGE_SIZE = 50;
/** 快捷范围按当前统计截止日算（截止日可能已随增量导入延后） */
const presets = (): Array<{ label: string; from: string; to: string }> => [
  { label: `近一周（${daysBeforeCutoff(6).slice(5)} 至 ${CUTOFF.slice(5)}）`, from: daysBeforeCutoff(6), to: CUTOFF },
  { label: '11 月', from: '2026-11-01', to: '2026-11-30' },
  { label: '全部（06-01 起）', from: DATA_START, to: CUTOFF },
];
const DONE_TEXT: Record<DailyAction, string> = {
  submit: '已提交，等待主管审核',
  resubmit: '已修订重提，等待主管审核',
  approve: '已审核通过，这份日报将计入周报月报',
  return: '已退回，等待填报员修改重提',
};

interface Success {
  text: string;
  reportId?: string;
  oaId?: string;
  trace?: Trace | null;
}

export default function Daily() {
  const { role, toast } = useApp();
  const isFiller = role === 'filler';

  const [dateFrom, setDateFrom] = useState('2026-11-01');
  const [dateTo, setDateTo] = useState(CUTOFF);
  const [status, setStatus] = useState(isFiller ? '' : 'submitted');
  const [line, setLine] = useState('');
  const [page, setPage] = useState(1);

  const [formState, setFormState] = useState<{ report: DailyReport | null; date?: string; key: number } | null>(null);
  const [flow, setFlow] = useState<{ report: DailyReport; action: DailyAction } | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [success, setSuccess] = useState<Success | null>(null);

  const cal = useAsync(() => api.dailyCalendar({ date_from: dateFrom, date_to: dateTo }), [dateFrom, dateTo]);
  const list = useAsync(
    () =>
      api.dailyList({
        date_from: dateFrom,
        date_to: dateTo,
        status: status || undefined,
        line: isFiller ? undefined : line || undefined,
        page,
        page_size: PAGE_SIZE,
      }),
    [dateFrom, dateTo, status, line, page, isFiller],
  );
  const reloadCal = cal.reload;
  const reloadList = list.reload;
  const refreshAll = useCallback(() => {
    reloadCal();
    reloadList();
  }, [reloadCal, reloadList]);

  const rows = itemsOf<DailyReport>(list.data);
  const total = typeof list.data?.total === 'number' ? list.data.total : rows.length;
  const returnedCount = (cal.data?.items ?? []).filter((i) => i?.state === 'returned').length;

  const setRange = (from: string, to: string) => {
    setDateFrom(from);
    setDateTo(to);
    setPage(1);
  };
  const clampDate = (v: string, fallback: string) => (!v ? fallback : v < DATA_START ? DATA_START : v > CUTOFF ? CUTOFF : v);

  const openForm = (report: DailyReport | null, date?: string) => setFormState({ report, date, key: Date.now() });
  const startFlow = (report: DailyReport, action: DailyAction) => {
    setFormState(null);
    setFlow({ report, action });
  };

  const onFlowDone = (action: DailyAction, res: DailyActionDone, fallbackId: string) => {
    const text = DONE_TEXT[action];
    toast(action === 'submit' ? '已提交，等待主管审核' : text, 'success');
    setFlow(null);
    setSuccess({ text, reportId: res?.report?.report_id ?? fallbackId, oaId: res?.oa_record?.oa_id, trace: res?.trace ?? null });
    refreshAll();
  };

  const statusOptions: Array<[string, string]> = [
    ['', '全部'],
    ...(isFiller ? ([['draft', '草稿']] as Array<[string, string]>) : []),
    ['submitted', '已提交待审'],
    ['returned', '退回待改'],
    ['approved', '审核通过'],
  ];

  const actionsFor = (r: DailyReport) => {
    const view = (
      <Button size="sm" variant="ghost" onClick={() => setDetailId(r.report_id)}>
        查看
      </Button>
    );
    if (isFiller) {
      if (r.status === 'draft')
        return (
          <>
            <Button size="sm" onClick={() => openForm(r)}>
              继续填写
            </Button>
            <Button size="sm" variant="primary" onClick={() => startFlow(r, 'submit')}>
              提交
            </Button>
          </>
        );
      if (r.status === 'returned')
        return (
          <>
            <Button size="sm" variant="primary" onClick={() => openForm(r)}>
              修改并重提
            </Button>
            {view}
          </>
        );
      return view;
    }
    if (r.status === 'submitted')
      return (
        <>
          <Button size="sm" variant="primary" onClick={() => startFlow(r, 'approve')}>
            通过
          </Button>
          <Button size="sm" onClick={() => startFlow(r, 'return')}>
            退回
          </Button>
          {view}
        </>
      );
    return view;
  };

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={isFiller ? '本线日报' : '日报审核'}
        desc={isFiller ? '看本线哪些日子该报、还缺哪天；填好后提交给主管审核，被退回的按意见修改后重提。' : '两条线的日报都在这里。待审的可以通过或退回。'}
        actions={
          <>
            <Button icon={<RefreshCw size={16} aria-hidden />} onClick={refreshAll}>
              刷新
            </Button>
            {isFiller ? (
              <Button variant="primary" icon={<Plus size={16} aria-hidden />} onClick={() => openForm(null)}>
                填一份日报
              </Button>
            ) : null}
          </>
        }
      />

      {success ? (
        <div className="flex flex-col gap-2">
          <Notice tone="success" title={success.text}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-caption text-ink-2">
              {success.reportId ? <span>日报 {success.reportId}</span> : null}
              {success.oaId ? <span>办理记录编号 {success.oaId}</span> : null}
              <button type="button" className="cursor-pointer border-0 bg-transparent p-0 text-caption text-accent hover:underline" onClick={() => setSuccess(null)}>
                知道了
              </button>
            </div>
          </Notice>
          <TraceFold trace={success.trace} />
        </div>
      ) : null}

      {isFiller && returnedCount > 0 ? (
        <Notice tone="warning" title={`有 ${returnedCount} 份日报被退回，请按退回意见修改后重提`}>
          在下方列表把状态选成「退回待改」，点「修改并重提」。
        </Notice>
      ) : null}

      <Card pad={16}>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-caption text-ink-2">开始日期</span>
            <input
              type="date"
              className={cx(inputCls, 'w-40')}
              value={dateFrom}
              min={DATA_START}
              max={dateTo || CUTOFF}
              onChange={(e) => setRange(clampDate(e.target.value, DATA_START), dateTo)}
            />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-caption text-ink-2">结束日期</span>
            <input
              type="date"
              className={cx(inputCls, 'w-40')}
              value={dateTo}
              min={dateFrom || DATA_START}
              max={CUTOFF}
              onChange={(e) => setRange(dateFrom, clampDate(e.target.value, CUTOFF))}
            />
          </label>
          <div className="flex flex-wrap gap-2">
            {presets().map((p) => (
              <Button key={p.label} size="sm" variant={dateFrom === p.from && dateTo === p.to ? 'primary' : 'default'} onClick={() => setRange(p.from, p.to)}>
                {p.label}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      <CalendarPanel
        data={cal.data}
        loading={cal.loading}
        error={cal.error}
        onRetry={cal.reload}
        twoLines={!isFiller}
        onFill={isFiller ? (d) => openForm(null, d) : undefined}
      />

      <Card
        title={isFiller ? '本线日报列表' : '两线日报列表'}
        desc="点「查看」可看详情和办理记录。"
        pad={0}
        actions={
          <>
            <ExportButton
              size="sm"
              path="/daily"
              query={{ date_from: dateFrom, date_to: dateTo, status: status || undefined, line: isFiller ? undefined : line || undefined, format: 'xlsx' }}
              filename={`日报列表_${dateFrom}_${dateTo}.xlsx`}
            />
            <label className="flex items-center gap-2 text-caption whitespace-nowrap text-ink-2">
              状态
              <select className={cx(inputCls, 'w-32')} value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
                {statusOptions.map(([v, t]) => (
                  <option key={v} value={v}>
                    {t}
                  </option>
                ))}
              </select>
            </label>
            {!isFiller ? (
              <label className="flex items-center gap-2 text-caption whitespace-nowrap text-ink-2">
                产线
                <select className={cx(inputCls, 'w-24')} value={line} onChange={(e) => { setLine(e.target.value); setPage(1); }}>
                  <option value="">全部</option>
                  <option value="A">A 线</option>
                  <option value="B">B 线</option>
                </select>
              </label>
            ) : null}
          </>
        }
      >
        {list.loading && !list.data ? (
          <Loading />
        ) : list.error ? (
          <div className="p-4">
            <ErrorState error={list.error} onRetry={list.reload} />
          </div>
        ) : rows.length === 0 ? (
          <Empty
            title={status ? '没有符合这个状态的日报' : '这个日期范围内没有日报'}
            hint={
              isFiller
                ? '可以把状态改成「全部」、换个日期范围，或点右上角「填一份日报」。'
                : status === 'submitted'
                  ? '目前没有待审的日报。可以把上面的「状态」改成「全部」查看其它状态。'
                  : '可以把状态改成「全部」或换个日期范围。'
            }
          />
        ) : (
          <>
            <TableWrap>
              <thead>
                <tr>
                  <th>编号</th>
                  <th>日期</th>
                  <th>产线</th>
                  <th>计划 / 完工 / 检验 / 合格</th>
                  <th>计划完成率</th>
                  <th>检验合格率</th>
                  <th>状态</th>
                  <th>来源</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.report_id} className="hover:bg-surface-alt">
                    <td className="font-mono text-caption whitespace-nowrap">{r.report_id}</td>
                    <td className="whitespace-nowrap">{r.date}</td>
                    <td className="whitespace-nowrap">{r.line_id ? `${r.line_id} 线` : '—'}</td>
                    <td className="whitespace-nowrap">
                      {fmtNum(r.planned_qty)} / {fmtNum(r.completed_qty)} / {fmtNum(r.inspected_qty)} / {fmtNum(r.qualified_qty)}
                    </td>
                    <td className="whitespace-nowrap">{rateText(r.plan_completion_rate)}</td>
                    <td className="whitespace-nowrap">{rateText(r.inspection_pass_rate)}</td>
                    <td className="min-w-32">
                      <StatusBadge status={r.status} text={r.status_text} />
                      {r.status === 'returned' && r.return_reason ? <div className="mt-1 max-w-60 text-caption text-warning break-words">退回意见：{r.return_reason}</div> : null}
                    </td>
                    <td className="whitespace-nowrap text-caption">{SOURCE_TEXT[r.source ?? ''] ?? r.source ?? '—'}</td>
                    <td>
                      <div className="flex flex-wrap gap-1">{actionsFor(r)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <Pager page={page} pageSize={PAGE_SIZE} total={total} onPage={setPage} />
          </>
        )}
      </Card>

      {formState ? (
        <DailyForm
          key={formState.key}
          report={formState.report}
          initialDate={formState.date}
          onClose={() => setFormState(null)}
          onSaved={refreshAll}
          onSubmit={startFlow}
        />
      ) : null}

      {flow ? (
        <ActionFlow
          key={`${flow.report.report_id}-${flow.action}`}
          report={flow.report}
          action={flow.action}
          onClose={() => setFlow(null)}
          onStale={refreshAll}
          onDone={(res) => onFlowDone(flow.action, res, flow.report.report_id)}
        />
      ) : null}

      {detailId ? <DetailModal reportId={detailId} onClose={() => setDetailId(null)} /> : null}
    </div>
  );
}
