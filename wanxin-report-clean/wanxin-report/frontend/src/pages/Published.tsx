// 正式报表（生产主管与管理人员）：已签发正式版列表、全文与版本对比。
import { useEffect, useMemo, useState } from 'react';
import { FileText } from 'lucide-react';
import { api, unwrap } from '../api';
import type { PublishedMeta, PublishedReport } from '../api';
import { useApp } from '../app-context';
import { ReportSheet } from '../components/ReportSheet';
import { ExportButton } from '../components/ExportButton';
import { Badge, Button, Card, Empty, ErrorState, Field, Loading, PageHeader, Pager, PartialBadge, TableWrap, cx, fmtNum, fmtTime, inputCls, scopeText, typeText, useAsync } from '../ui';

const METRIC_TEXT: Record<string, string> = {
  planned_qty: '计划量',
  completed_qty: '完工量',
  inspected_qty: '检验量',
  qualified_qty: '合格量',
  plan_completion_rate: '计划完成率',
  inspection_pass_rate: '检验合格率',
  active_due_orders: '在期工单数',
  order_qty: '订单数量',
  required: '应报',
  approved: '已通过',
  missing: '未报',
  not_approved: '未通过',
  mes: 'MES',
  erp: 'ERP',
  coverage: '覆盖',
  value: '数值',
};
const metricName = (k: string) => METRIC_TEXT[k] ?? k;

function plain(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') return fmtNum(v);
  if (typeof v === 'string') return v;
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>;
    if (typeof o.text === 'string') return o.text;
    if (typeof o.value === 'number') return fmtNum(o.value);
  }
  return '—';
}

interface DiffRow {
  name: string;
  from: string;
  to: string;
  delta: string;
}

function isTriple(o: Record<string, unknown>): boolean {
  return 'from' in o || 'to' in o || 'delta' in o;
}

function diffRows(diff: Record<string, unknown>, prefix = ''): DiffRow[] {
  const rows: DiffRow[] = [];
  for (const [k, v] of Object.entries(diff)) {
    const name = prefix ? `${metricName(prefix)} · ${metricName(k)}` : metricName(k);
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      const o = v as Record<string, unknown>;
      if (isTriple(o)) {
        rows.push({ name, from: plain(o.from), to: plain(o.to), delta: plain(o.delta) });
      } else if (!prefix) {
        rows.push(...diffRows(o, k));
      } else {
        rows.push({ name, from: '—', to: '—', delta: plain(o) });
      }
    } else if (!Array.isArray(v)) {
      rows.push({ name, from: '—', to: '—', delta: plain(v) });
    }
  }
  return rows;
}

function DiffTable({ diff }: { diff: Record<string, unknown> | null | undefined }) {
  const rows = diff && typeof diff === 'object' ? diffRows(diff) : [];
  if (rows.length === 0) return <div className="text-body text-ink-2">没有可比对的差异数据。</div>;
  return (
    <div className="rounded-control border border-line">
      <TableWrap>
        <thead>
          <tr>
            <th>指标</th>
            <th>对比版本</th>
            <th>当前版本</th>
            <th>差值</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}>
              <td className="break-words">{r.name}</td>
              <td>{r.from}</td>
              <td>{r.to}</td>
              <td className="font-semibold">{r.delta}</td>
            </tr>
          ))}
        </tbody>
      </TableWrap>
    </div>
  );
}

function CompareBox({ current, older }: { current: PublishedReport; older: PublishedMeta[] }) {
  const [ver, setVer] = useState('');
  const st = useAsync(
    () => (ver ? api.publishedDetail(current.report_no, ver) : Promise.resolve(null)),
    [current.report_no, ver],
  );
  useEffect(() => setVer(''), [current.report_no]);
  const diff = st.data ? ((st.data as { diff?: Record<string, unknown> | null }).diff ?? null) : null;
  return (
    <Card title="版本对比" desc="同一期、同一范围的不同正式版之间，各指标差多少">
      <div className="flex flex-col gap-3">
        <Field label="选择对比版本">
          <select className={cx(inputCls, 'w-56')} value={ver} onChange={(e) => setVer(e.target.value)}>
            <option value="">不对比</option>
            {older.map((o) => (
              <option key={o.report_no} value={o.version}>
                与 {o.version} 对比
              </option>
            ))}
          </select>
        </Field>
        {!ver ? null : st.loading ? <Loading text="正在比对…" /> : st.error ? <ErrorState error={st.error} onRetry={st.reload} compact /> : <DiffTable diff={diff} />}
      </div>
    </Card>
  );
}

function verNum(v?: string): number {
  const m = /(\d+)/.exec(v ?? '');
  return m ? Number(m[1]) : 0;
}

function Detail({ reportNo, list }: { reportNo: string; list: PublishedMeta[] }) {
  const st = useAsync(() => api.publishedDetail(reportNo), [reportNo]);
  const detail = st.data ? unwrap<PublishedReport>(st.data, 'published') : null;
  // 同（type, period_key, scope）更早版本：先从当前列表找，列表被筛掉时再单独查
  const siblings = useAsync(
    () =>
      detail
        ? api.publishedList({ type: detail.type, period_key: detail.period_key, scope: detail.scope, page_size: 50 })
        : Promise.resolve(null),
    [detail?.report_no],
  );
  const older = useMemo(() => {
    if (!detail) return [];
    const src = Array.isArray(siblings.data?.items) ? siblings.data.items : list;
    return src
      .filter((x) => x.type === detail.type && x.period_key === detail.period_key && x.scope === detail.scope && verNum(x.version) < verNum(detail.version))
      .sort((a, b) => verNum(b.version) - verNum(a.version));
  }, [detail, siblings.data, list]);

  if (st.loading) return <Card><Loading text="正在读取正式版全文…" /></Card>;
  if (st.error) return <ErrorState error={st.error} onRetry={st.reload} />;
  if (!detail || !detail.snapshot) {
    return (
      <Card>
        <Empty title="这份正式版没有可展示的正文" hint="请在左侧换一份查看；如一直如此，请联系生产主管。" />
      </Card>
    );
  }
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex justify-end">
        <ExportButton path={`/reports/published/${encodeURIComponent(detail.report_no)}`} query={{ format: 'xlsx' }} filename={`${detail.report_no}.xlsx`} />
      </div>
      <ReportSheet snapshot={detail.snapshot} published={detail} />
      {older.length > 0 ? <CompareBox current={detail} older={older} /> : null}
    </div>
  );
}

export default function Published() {
  const { role, params, go } = useApp();
  const isManager = role === 'manager';
  const [type, setType] = useState('');
  const [scope, setScope] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 20;
  const [selected, setSelected] = useState<string>(params.report_no ?? '');

  useEffect(() => {
    if (params.report_no) setSelected(params.report_no);
  }, [params.report_no]);

  const st = useAsync(() => api.publishedList({ type: type || undefined, scope: scope || undefined, page, page_size: pageSize }), [type, scope, page]);
  const items: PublishedMeta[] = Array.isArray(st.data?.items) ? st.data.items : [];
  const total = typeof st.data?.total === 'number' ? st.data.total : items.length;

  useEffect(() => {
    if (st.loading || items.length === 0) return;
    if (!selected) setSelected(items[0].report_no);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st.loading, st.data]);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title="正式报表" desc={isManager ? '这里只有已签发的正式周报、月报。' : '已签发的正式版，按发布时间倒序。'} />
      {isManager ? <div className="-mt-2 text-caption text-ink-3">管理人员看到的是正式版汇总，不含日报明细与审核意见。</div> : null}

      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <Field label="类型">
            <select
              className={cx(inputCls, 'w-36')}
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部</option>
              <option value="weekly">周报</option>
              <option value="monthly">月报</option>
            </select>
          </Field>
          <Field label="范围">
            <select
              className={cx(inputCls, 'w-36')}
              value={scope}
              onChange={(e) => {
                setScope(e.target.value);
                setPage(1);
              }}
            >
              <option value="">全部</option>
              <option value="ALL">两线合计</option>
              <option value="A">A 线</option>
              <option value="B">B 线</option>
            </select>
          </Field>
        </div>
      </Card>

      {st.loading ? (
        <Card>
          <Loading text="正在读取正式报表…" />
        </Card>
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : items.length === 0 && !selected ? (
        <Card>
          <Empty
            title={type || scope ? '没有符合筛选条件的正式报表' : '还没有已签发的正式报表'}
            hint={
              type || scope
                ? '可把类型、范围改回「全部」再看。'
                : isManager
                  ? '请联系生产主管签发后再来查看。'
                  : '先到「报表预览与签发」核对数字，再签发为正式版。'
            }
            action={
              !isManager && !(type || scope) ? (
                <Button variant="primary" onClick={() => go('preview')}>
                  去预览并签发
                </Button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <Card pad={0} title="正式版列表" desc={`共 ${total} 份`}>
            {items.length === 0 ? (
              <div className="p-4 text-body text-ink-2">当前筛选下没有正式版。</div>
            ) : (
              <ul className="m-0 flex list-none flex-col p-0">
                {items.map((it) => {
                  const on = it.report_no === selected;
                  return (
                    <li key={it.report_no} className="p-1">
                      <button
                        type="button"
                        onClick={() => setSelected(it.report_no)}
                        aria-current={on ? 'true' : undefined}
                        className={cx(
                          'press flex w-full cursor-pointer flex-col gap-1 rounded-control border-0 px-3 py-2 text-left',
                          on ? 'bg-accent-soft' : 'bg-transparent hover:bg-ink/[0.04]',
                        )}
                      >
                        <span className="flex flex-wrap items-center gap-2">
                          <FileText size={16} className="shrink-0 text-ink-2" aria-hidden />
                          <span className="text-body font-semibold text-ink">
                            {typeText(it.type)} · {scopeText(it.scope)}
                          </span>
                          <Badge tone="success">{it.version}</Badge>
                          {it.partial ? <PartialBadge /> : null}
                        </span>
                        <span className="text-caption text-ink-2">
                          {it.period_start} 至 {it.period_end}
                        </span>
                        <span className="font-mono text-caption text-ink-3 break-all">{it.report_no}</span>
                        <span className="text-caption text-ink-3">发布于 {fmtTime(it.published_at)}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {total > pageSize ? <Pager page={page} pageSize={pageSize} total={total} onPage={setPage} /> : null}
          </Card>
          <div className="min-w-0">
            {selected ? (
              <Detail reportNo={selected} list={items} />
            ) : (
              <Card>
                <Empty title="还没有选中报表" hint="点左侧列表里的一份正式版查看全文。" />
              </Card>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
