// 报表预览与签发（仅生产主管）：选类型/周期/范围 → 预览 → 二次确认签发。
import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Eye, FileCheck2, RefreshCw } from 'lucide-react';
import { api, unwrap } from '../api';
import type { ApiError, ConfirmPreview, ErpOrder, Page, PublishDone, PublishedMeta, ReportSnapshot, ReportType, Scope } from '../api';
import { useApp } from '../app-context';
import { ExportButton } from '../components/ExportButton';
import { CUTOFF, DATA_START } from './daily/dates';
import { ReportSheet } from '../components/ReportSheet';
import { TraceFold } from '../components/TraceTimeline';
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorState,
  Field,
  KV,
  Loading,
  Modal,
  Notice,
  PageHeader,
  PartialBadge,
  Pager,
  TableWrap,
  cx,
  fmtNum,
  fmtTime,
  inputCls,
  rateText,
  scopeText,
  toApiError,
  typeText,
  useAsync,
  Seg,
} from '../ui';

const DEF_WEEK = '2026-11-30';
const DEF_MONTH = '2026-11';

interface Query {
  type: ReportType;
  period: string;
  scope: Scope;
}

function ErpOrdersCard({ snap }: { snap: ReportSnapshot }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const pageSize = 20;
  const [state, setState] = useState<{ data: Page<ErpOrder> | null; error: ApiError | null; loading: boolean }>({ data: null, error: null, loading: false });
  const [tick, setTick] = useState(0);
  const dueFrom = snap.period_start;
  const dueTo = snap.effective_end ?? snap.period_end;
  const line = snap.scope === 'ALL' ? undefined : snap.scope;

  useEffect(() => {
    setPage(1);
  }, [dueFrom, dueTo, line]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    api.erpOrders({ due_from: dueFrom, due_to: dueTo, line, page, page_size: pageSize }).then(
      (d) => alive && setState({ data: d, error: null, loading: false }),
      (e) => alive && setState({ data: null, error: toApiError(e), loading: false }),
    );
    return () => {
      alive = false;
    };
  }, [open, dueFrom, dueTo, line, page, tick]);

  const items = Array.isArray(state.data?.items) ? state.data.items : Array.isArray(state.data) ? (state.data as unknown as ErpOrder[]) : [];
  const total = typeof state.data?.total === 'number' ? state.data.total : items.length;

  return (
    <section className="mat-glass min-w-0 rounded-card">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full cursor-pointer flex-wrap items-center gap-2 rounded-card border-0 bg-transparent px-4 py-3 text-left hover:bg-surface-alt"
      >
        {open ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
        <span className="text-card-title font-semibold text-ink">本期 ERP 工单明细</span>
        <span className="text-caption text-ink-2">
          交期 {dueFrom} 至 {dueTo} · {scopeText(snap.scope)}
        </span>
      </button>
      {open ? (
        <div className="border-t border-line">
          {state.loading ? (
            <Loading text="正在读取工单…" />
          ) : state.error ? (
            <div className="p-4">
              <ErrorState error={state.error} onRetry={() => setTick((t) => t + 1)} />
            </div>
          ) : items.length === 0 ? (
            <Empty title="这一期没有交期落在范围内的工单" hint="可换一个周期或范围再预览。" />
          ) : (
            <>
              <TableWrap>
                <thead>
                  <tr>
                    <th>工单编号</th>
                    <th>产线</th>
                    <th>交期</th>
                    <th>订单数量</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((o, i) => (
                    <tr key={`${o.order_id}${i}`}>
                      <td className="font-mono break-all">{o.order_id ?? '—'}</td>
                      <td className="whitespace-nowrap">{o.line_id ? `${o.line_id} 线` : '—'}</td>
                      <td className="whitespace-nowrap">{o.due_date ?? '—'}</td>
                      <td>{o.order_qty === undefined ? '—' : `${fmtNum(o.order_qty)} 件`}</td>
                      <td>
                        {o.status === 'active' ? (
                          <Badge tone="success">有效</Badge>
                        ) : o.status === 'cancelled' ? (
                          <Badge tone="neutral">已取消</Badge>
                        ) : (
                          <Badge>{o.status ?? '—'}</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
              <Pager page={page} pageSize={pageSize} total={total} onPage={setPage} />
            </>
          )}
        </div>
      ) : null}
    </section>
  );
}

function VersionsCard({ q, periodKey }: { q: Query; periodKey: string }) {
  const { go } = useApp();
  const st = useAsync(() => api.publishedList({ type: q.type, period_key: periodKey, scope: q.scope }), [q.type, periodKey, q.scope]);
  const items: PublishedMeta[] = Array.isArray(st.data?.items) ? st.data.items : [];
  return (
    <Card title="本期同范围已签发的版本" desc={`${typeText(q.type)} · ${periodKey} · ${scopeText(q.scope)}`}>
      {st.loading ? (
        <Loading />
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} compact />
      ) : items.length === 0 ? (
        <div className="text-body text-ink-2">这一期还没有正式版。确认预览无误后，点上方「签发为正式版」。</div>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {items.map((it) => (
            <li key={it.report_no} className="flex flex-wrap items-center gap-2">
              <Badge tone="success">{it.version}</Badge>
              <span className="font-mono text-caption break-all">{it.report_no}</span>
              <span className="text-caption text-ink-2">{fmtTime(it.published_at)}</span>
              <Button size="sm" variant="ghost" onClick={() => go('published', { report_no: it.report_no })}>
                查看
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function ReportPreview() {
  const { params, go, toast } = useApp();
  const initType: ReportType = params.type === 'monthly' ? 'monthly' : 'weekly';
  const initScope: Scope = params.scope === 'A' || params.scope === 'B' ? params.scope : 'ALL';
  const initPeriod = params.period || (initType === 'monthly' ? DEF_MONTH : DEF_WEEK);

  const [type, setType] = useState<ReportType>(initType);
  const [week, setWeek] = useState(initType === 'weekly' ? initPeriod : DEF_WEEK);
  const [month, setMonth] = useState(initType === 'monthly' ? initPeriod : DEF_MONTH);
  const [scope, setScope] = useState<Scope>(initScope);

  const [query, setQuery] = useState<Query>({ type: initType, period: initPeriod, scope: initScope });
  const [snap, setSnap] = useState<ReportSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);

  // 签发流程
  const [pubBusy, setPubBusy] = useState(false);
  const [pubErr, setPubErr] = useState<ApiError | null>(null);
  const [confirm, setConfirm] = useState<ConfirmPreview | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmErr, setConfirmErr] = useState<ApiError | null>(null);
  const [done, setDone] = useState<PublishDone | null>(null);
  const [verKey, setVerKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    const seq = ++reqSeq.current;
    setLoading(true);
    setError(null);
    api.reportPreview(query).then(
      (d) => {
        if (seq !== reqSeq.current) return;
        setSnap(d);
        setLoading(false);
      },
      (e) => {
        if (seq !== reqSeq.current) return;
        setSnap(null);
        setError(toApiError(e));
        setLoading(false);
      },
    );
  }, [query, tick]);

  const runPreview = useCallback((q?: Query) => {
    setDone(null);
    setPubErr(null);
    if (q) {
      setType(q.type);
      setScope(q.scope);
      if (q.type === 'weekly') setWeek(q.period);
      else setMonth(q.period);
      setQuery(q);
    }
    setTick((t) => t + 1);
  }, []);

  const onPreview = () => runPreview({ type, period: type === 'weekly' ? week : month, scope });

  const startPublish = async () => {
    setPubBusy(true);
    setPubErr(null);
    setConfirmErr(null);
    try {
      const r = await api.reportPublish<ConfirmPreview>({ ...query, confirm: false });
      if (!r?.confirm_token) throw toApiError(null);
      setConfirm(r);
    } catch (e) {
      setPubErr(toApiError(e));
    } finally {
      setPubBusy(false);
    }
  };

  const doPublish = async () => {
    if (!confirm) return;
    setConfirmBusy(true);
    setConfirmErr(null);
    try {
      const r = await api.reportPublish<PublishDone>({ ...query, confirm: true, confirm_token: confirm.confirm_token });
      const pub = unwrap<PublishDone['published']>(r, 'published');
      const result: PublishDone = { published: pub, oa_record: r?.oa_record, trace: r?.trace };
      setDone(result);
      setConfirm(null);
      setVerKey((k) => k + 1);
      toast(`已签发 ${pub?.report_no ?? ''}`, 'success');
    } catch (e) {
      setConfirmErr(toApiError(e));
    } finally {
      setConfirmBusy(false);
    }
  };

  const confirmSnap = (confirm?.preview ? (unwrap<ReportSnapshot>(confirm.preview, 'snapshot') as ReportSnapshot) : null) ?? snap;
  const staleErr = confirmErr?.code === 'PREVIEW_STALE';
  const pubNo = done?.published;

  // 改动类型 / 周期 / 范围时，回到可签发的预览状态（点「预览」与快捷按钮走 runPreview，同样会清掉）
  const clearDone = () => {
    setDone(null);
    setPubErr(null);
  };

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title="报表预览与签发" desc="先预览，确认无误后签发为正式版。签发后不可修改，只能出新版本。" />

      <Card title="选择要预览的报表">
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-end gap-4">
            <Field label="类型">
              <Seg<ReportType>
                value={type}
                options={[
                  ['weekly', '周报'],
                  ['monthly', '月报'],
                ]}
                onChange={(v) => {
                  setType(v);
                  clearDone();
                }}
              />
            </Field>
            {type === 'weekly' ? (
              <Field label="周期（这一周里任选一天）">
                <input type="date" title="选这一周里的任意一天" className={cx(inputCls, 'w-44')} value={week} min={DATA_START} max={CUTOFF} onChange={(e) => {
                    setWeek(e.target.value);
                    clearDone();
                  }} />
              </Field>
            ) : (
              <Field label="月份">
                <input type="month" className={cx(inputCls, 'w-44')} value={month} min="2026-06" max="2026-12" onChange={(e) => {
                    setMonth(e.target.value);
                    clearDone();
                  }} />
              </Field>
            )}
            <Field label="范围">
              <Seg<Scope>
                value={scope}
                options={[
                  ['ALL', '两线合计'],
                  ['A', 'A 线'],
                  ['B', 'B 线'],
                ]}
                onChange={(v) => {
                  setScope(v);
                  clearDone();
                }}
              />
            </Field>
            <Button variant="primary" icon={<Eye size={16} aria-hidden />} onClick={onPreview} loading={loading}>
              预览
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-caption text-ink-2">
            <span>快捷：</span>
            <Button size="sm" onClick={() => runPreview({ type: 'weekly', period: DEF_WEEK, scope })}>
              11-30 至 12-06 周报
            </Button>
            <Button size="sm" onClick={() => runPreview({ type: 'monthly', period: DEF_MONTH, scope })}>
              11 月月报
            </Button>
          </div>
        </div>
      </Card>

      {done && pubNo ? (
        <div className="flex flex-col gap-2">
          <Notice tone="success" title={`已签发 ${pubNo.report_no ?? ''}（${pubNo.version ?? ''}）`}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              {pubNo.oa_record_id || done.oa_record?.oa_id ? (
                <span className="text-caption text-ink-2 break-all">办理记录编号：{pubNo.oa_record_id ?? done.oa_record?.oa_id}</span>
              ) : null}
              <span className="text-caption text-ink-2">管理人员现在可以在「正式报表」里查看。</span>
              <Button size="sm" variant="primary" icon={<FileCheck2 size={12} aria-hidden />} onClick={() => go('published', { report_no: pubNo.report_no })}>
                去正式报表查看
              </Button>
            </div>
          </Notice>
          <TraceFold trace={done.trace} />
        </div>
      ) : null}

      {loading && !snap ? (
        <Card>
          <Loading text="正在计算预览…" />
        </Card>
      ) : error ? (
        <ErrorState error={error} onRetry={() => setTick((t) => t + 1)} />
      ) : !snap ? (
        <Card>
          <Empty title="还没有预览" hint="选好类型、周期和范围后，点「预览」。" />
        </Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2 text-body text-ink-2">
              <span>
                当前预览：{typeText(snap.type)} · {snap.period_start} 至 {snap.period_end} · {scopeText(snap.scope)}
              </span>
              {loading ? <span className="text-caption">正在刷新…</span> : null}
            </div>
            <div className="flex flex-wrap gap-2">
              {pubNo ? (
                <ExportButton path={`/reports/published/${encodeURIComponent(pubNo.report_no)}`} query={{ format: 'xlsx' }} filename={`${pubNo.report_no}.xlsx`} />
              ) : (
                <ExportButton
                  path="/reports/preview"
                  query={{ type: snap.type, period: query.period, scope: snap.scope, format: 'xlsx' }}
                  filename={`预览_${typeText(snap.type)}_${snap.period_start}_${scopeText(snap.scope)}.xlsx`}
                  disabled={loading}
                />
              )}
              <Button icon={<RefreshCw size={16} aria-hidden />} onClick={() => setTick((t) => t + 1)} disabled={loading}>
                重新预览
              </Button>
              {pubNo ? null : (
                <Button variant="primary" icon={<FileCheck2 size={16} aria-hidden />} onClick={startPublish} loading={pubBusy} disabled={loading}>
                  签发为正式版
                </Button>
              )}
            </div>
          </div>
          {pubErr ? <ErrorState error={pubErr} compact /> : null}
          <ReportSheet snapshot={pubNo ? (pubNo.snapshot ?? snap) : snap} published={pubNo ?? null} />
          <ErpOrdersCard snap={snap} />
          {snap.period_key ? <VersionsCard key={`${snap.period_key}-${query.scope}-${verKey}`} q={query} periodKey={snap.period_key} /> : null}
        </>
      )}

      <Modal
        open={!!confirm}
        width={640}
        title="确认签发为正式版"
        onClose={confirmBusy ? () => undefined : () => setConfirm(null)}
        footer={
          <>
            <Button onClick={() => setConfirm(null)} disabled={confirmBusy}>
              再想想
            </Button>
            {staleErr ? (
              <Button
                variant="primary"
                icon={<RefreshCw size={16} aria-hidden />}
                onClick={() => {
                  setConfirm(null);
                  setConfirmErr(null);
                  setTick((t) => t + 1);
                }}
              >
                重新预览
              </Button>
            ) : (
              <Button variant="primary" loading={confirmBusy} onClick={doPublish} disabled={confirmErr?.code === 'PUBLISH_NO_CHANGE'}>
                确认签发
              </Button>
            )}
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <KV
            items={[
              ['类型', typeText(confirmSnap?.type ?? query.type)],
              ['期间', `${confirmSnap?.period_start ?? '—'} 至 ${confirmSnap?.period_end ?? '—'}`],
              ['范围', scopeText(confirmSnap?.scope ?? query.scope)],
              ['数据完整性', confirmSnap?.partial ? <PartialBadge label={confirmSnap.partial_label} /> : <Badge tone="success">完整</Badge>],
              ['计划完成率', rateText(confirmSnap?.mes?.plan_completion_rate)],
              ['检验合格率', rateText(confirmSnap?.mes?.inspection_pass_rate)],
              ['已通过 / 应报', `${fmtNum(confirmSnap?.coverage?.approved)} / ${fmtNum(confirmSnap?.coverage?.required)}`],
            ]}
          />
          {confirmSnap?.partial ? <Notice tone="warning">本期仍是部分数据，签发后正式版会带“部分数据”标注。</Notice> : null}
          <Notice tone="info">签发后生成不可修改的正式版，管理人员即可查看。</Notice>
          {confirm?.expires_at ? <div className="text-caption text-ink-3">本次确认有效期至 {fmtTime(confirm.expires_at)}</div> : null}
          {confirmErr ? <ErrorState error={confirmErr} compact /> : null}
        </div>
      </Modal>
    </div>
  );
}
