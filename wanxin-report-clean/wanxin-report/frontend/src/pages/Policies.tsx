// 制度：现行制度清单（接口 24）、条款详情（接口 25）、统计口径配置只读（接口 35）。
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Search } from 'lucide-react';
import { api, unwrap } from '../api';
import type { KbDoc } from '../api';
import { useApp } from '../app-context';
import { Badge, Card, Empty, ErrorState, Loading, PageHeader, cx, inputCls, useAsync } from '../ui';

interface Clause {
  clause_no: string;
  title: string;
  text: string;
}

function str(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'string') return v;
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  return '';
}

function readClauses(data: unknown): Clause[] {
  const doc = unwrap<Record<string, unknown>>(data, 'doc') ?? {};
  let raw: unknown = doc.clauses;
  if (!Array.isArray(raw) && data && typeof data === 'object') raw = (data as Record<string, unknown>).clauses;
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((c): c is Record<string, unknown> => !!c && typeof c === 'object')
    .map((c) => ({
      clause_no: str(c.clause_no ?? c.no ?? c.id),
      title: str(c.title),
      text: str(c.text) || str(c.content) || str(c.quote),
    }));
}

function AudienceBadge({ audience }: { audience?: string }) {
  if (audience === 'supervisor') return <Badge tone="warning">仅主管可见</Badge>;
  if (audience === 'all') return <Badge tone="success">全员公开</Badge>;
  return null;
}

function DocDetail({ meta }: { meta: KbDoc }) {
  const [q, setQ] = useState('');
  const st = useAsync(() => api.kbDoc(meta.doc_id), [meta.doc_id]);
  useEffect(() => setQ(''), [meta.doc_id]);

  const doc = st.data ? unwrap<Partial<KbDoc>>(st.data, 'doc') : null;
  const docId = str(doc?.doc_id) || meta.doc_id;
  const version = str(doc?.version) || meta.version;
  const title = str(doc?.title) || meta.title;
  const clauses = useMemo(() => (st.data ? readClauses(st.data) : []), [st.data]);
  const kw = q.trim();
  const shown = kw ? clauses.filter((c) => c.title.includes(kw) || c.text.includes(kw) || c.clause_no.includes(kw)) : clauses;

  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          <span className="break-words">{title}</span>
        </span>
      }
      desc={
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-mono">{docId}</span>
          <Badge tone="info">{version}</Badge>
          <AudienceBadge audience={str(doc?.audience) || meta.audience} />
        </span>
      }
    >
      {st.loading ? (
        <Loading text="正在读取条款…" />
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : (
        <div className="flex flex-col gap-3">
          <label className="relative block">
            <Search size={16} className="absolute top-2 left-2 text-ink-3" aria-hidden />
            <input className={cx(inputCls, 'pl-8')} placeholder="在本制度条款里搜索，如「计划完成率」" value={q} onChange={(e) => setQ(e.target.value)} aria-label="条款内搜索" />
          </label>
          {clauses.length === 0 ? (
            <Empty title="这份制度没有可显示的条款" hint="服务没有返回条款内容。可以换一份制度看看，或稍后点重试。" />
          ) : shown.length === 0 ? (
            <Empty title={`没有找到包含「${kw}」的条款`} hint="换个关键词，或清空搜索框查看全部条款。" />
          ) : (
            <ol className="m-0 flex list-none flex-col gap-3 p-0">
              {shown.map((c, i) => (
                <li key={`${c.clause_no}-${i}`} className="min-w-0 rounded-control border border-line bg-surface-alt p-3">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <span className="text-body font-semibold text-ink break-words">
                      第 {c.clause_no || '—'} 条 {c.title}
                    </span>
                    <Badge tone="info" title="对话回答引用本条款时显示的标签">
                      {docId} {version} 第 {c.clause_no || '—'} 条
                    </Badge>
                  </div>
                  <div className="text-body text-ink-2 whitespace-pre-wrap break-words">{c.text || '（本条没有正文）'}</div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </Card>
  );
}

const CONFIG_KEY_TEXT: Record<string, string> = {
  cutoff_date: '统计截止日',
  data_start: '数据起始日',
  week: '自然周',
  month: '自然月',
  plan_completion_rate: '计划完成率',
  inspection_pass_rate: '检验合格率',
  policy: '依据制度',
  scopes: '范围',
  scope: '范围',
  formula: '计算公式',
  numerator: '分子',
  denominator: '分母',
  rounding: '取舍规则',
  decimals: '保留小数位',
  zero_denominator: '分母为零时',
  timezone: '时区',
  rule: '规则',
  label: '名称',
  name: '名称',
  description: '说明',
  version: '版本',
  doc_id: '制度编号',
  clause_no: '条款号',
  periods: '统计周期',
  rates: '比率口径',
  partial_rule: '部分数据规则',
  included_status: '计入的日报状态',
};
const keyText = (k: string) => CONFIG_KEY_TEXT[k] ?? k;

function scalarText(v: unknown): string | null {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'string') return v || '—';
  if (typeof v === 'number') return String(v);
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (Array.isArray(v) && v.every((x) => x === null || ['string', 'number', 'boolean'].includes(typeof x))) {
    return v.length ? v.map((x) => scalarText(x)).join('、') : '—';
  }
  return null;
}

function deepText(v: unknown): string {
  const s = scalarText(v);
  if (s !== null) return s;
  if (Array.isArray(v)) return `（共 ${v.length} 项）`;
  if (v && typeof v === 'object') return `（共 ${Object.keys(v).length} 项）`;
  return '—';
}

function ConfigValue({ v }: { v: unknown }) {
  const s = scalarText(v);
  if (s !== null) return <span className="break-words">{s}</span>;
  if (Array.isArray(v)) {
    return (
      <ul className="m-0 flex list-none flex-col gap-1 p-0 text-caption text-ink-2">
        {v.map((x, i) => (
          <li key={i} className="break-words">
            {x && typeof x === 'object' && !Array.isArray(x)
              ? Object.entries(x as Record<string, unknown>)
                  .map(([k, vv]) => `${keyText(k)}：${deepText(vv)}`)
                  .join('；')
              : deepText(x)}
          </li>
        ))}
      </ul>
    );
  }
  if (v && typeof v === 'object') {
    return (
      <ul className="m-0 flex list-none flex-col gap-1 p-0 text-caption text-ink-2">
        {Object.entries(v as Record<string, unknown>).map(([k, vv]) => (
          <li key={k} className="break-words">
            {keyText(k)}：{deepText(vv)}
          </li>
        ))}
      </ul>
    );
  }
  return <span>—</span>;
}

function MetricsConfig() {
  const st = useAsync(() => api.metricsConfig(), []);
  if (st.loading) return <Loading text="正在读取统计口径…" />;
  if (st.error) return <ErrorState error={st.error} onRetry={st.reload} />;
  const entries = st.data && typeof st.data === 'object' ? Object.entries(st.data) : [];
  if (entries.length === 0) return <Empty title="暂时没有统计口径配置" hint="服务没有返回口径配置，数字仍按制度条款由系统计算。可稍后再展开查看。" />;
  return (
    <dl className="m-0 grid grid-cols-1 gap-x-4 gap-y-2 text-body sm:grid-cols-[auto_1fr]">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-semibold text-ink-2 break-words">{keyText(k)}</dt>
          <dd className="m-0 min-w-0 text-ink">
            <ConfigValue v={v} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

export default function Policies() {
  const { role, params } = useApp();
  const st = useAsync(() => api.kbDocs(), []);
  const docs = st.data ?? [];
  const [selected, setSelected] = useState<string | null>(null);
  const [cfgOpen, setCfgOpen] = useState(false);

  useEffect(() => {
    if (!docs.length) return;
    setSelected((cur) => {
      if (cur && docs.some((d) => d.doc_id === cur)) return cur;
      const want = params.doc_id;
      if (want && docs.some((d) => d.doc_id === want)) return want;
      return docs[0].doc_id;
    });
  }, [docs, params.doc_id]);

  const current = docs.find((d) => d.doc_id === selected) ?? null;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={role === 'manager' ? '公开制度' : '制度'} desc="这里是你当前身份有权查阅的现行制度。对话里的回答会引用这里的条款。" />
      {st.loading ? (
        <Card>
          <Loading text="正在读取制度清单…" />
        </Card>
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : docs.length === 0 ? (
        <Card>
          <Empty title="当前身份没有可查阅的制度" hint="制度清单为空。可以点右上角身份按钮换成生产主管查看全部制度，或稍后刷新。" />
        </Card>
      ) : (
        <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[320px_1fr]">
          <nav aria-label="制度清单" className="flex min-w-0 flex-col gap-2">
            {docs.map((d) => {
              const active = d.doc_id === selected;
              return (
                <button
                  key={d.doc_id}
                  type="button"
                  onClick={() => setSelected(d.doc_id)}
                  aria-current={active ? 'true' : undefined}
                  className={cx(
                    'mat-glass press flex w-full min-w-0 cursor-pointer flex-col gap-1 rounded-card p-3 text-left',
                    active ? 'bg-white/95 outline-2 outline-accent/60' : 'hover:bg-white/90',
                  )}
                >
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-caption text-ink-2">{d.doc_id}</span>
                    <Badge tone="info">{d.version}</Badge>
                    <AudienceBadge audience={d.audience} />
                  </span>
                  <span className="text-body font-semibold text-ink break-words">{d.title}</span>
                </button>
              );
            })}
          </nav>
          <div className="min-w-0">{current ? <DocDetail meta={current} /> : null}</div>
        </div>
      )}

      <Card
        title={
          <button
            type="button"
            onClick={() => setCfgOpen((v) => !v)}
            aria-expanded={cfgOpen}
            className="inline-flex cursor-pointer items-center gap-2 border-0 bg-transparent p-0 text-card-title font-semibold text-ink"
          >
            {cfgOpen ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
            统计口径配置（只读）
          </button>
        }
        desc="周报月报与比率的计算口径，由系统按制度固定，页面只能查看。"
        pad={cfgOpen ? 16 : 0}
      >
        {cfgOpen ? <MetricsConfig /> : null}
      </Card>
    </div>
  );
}
