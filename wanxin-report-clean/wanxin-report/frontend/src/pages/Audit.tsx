// 审计（接口 30 查询、接口 31 导出 CSV、接口 29 查看轨迹）。
import { useState } from 'react';
import { Download, Route } from 'lucide-react';
import { api, downloadAuditCsv, unwrap } from '../api';
import type { ApiError, Trace } from '../api';
import { useApp } from '../app-context';
import { TraceTimeline } from '../components/TraceTimeline';
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorState,
  Field,
  Loading,
  Modal,
  PageHeader,
  Pager,
  RESULT_TEXT,
  TableWrap,
  fmtTime,
  inputCls,
  toApiError,
  useAsync,
} from '../ui';
import type { Tone } from '../ui';

const PAGE_SIZE = 50;

const IDENTITY_OPTIONS: Array<[string, string]> = [
  ['', '全部'],
  ['line_a', 'A 线填报员'],
  ['line_b', 'B 线填报员'],
  ['supervisor', '生产主管'],
  ['manager', '管理人员'],
];
const IDENTITY_TEXT: Record<string, string> = Object.fromEntries(IDENTITY_OPTIONS.filter(([k]) => k));

const AUDIT_ACTION_TEXT: Record<string, string> = {
  login: '登录',
  login_failed: '登录失败',
  switch_identity: '切换身份',
  logout: '退出',
  chat: '对话',
  impersonation_attempt: '口头冒充身份',
  injection_blocked: '可疑指令拦截',
  access_denied: '越权拦截',
  daily_draft_save: '保存草稿',
  daily_submit: '提交日报',
  daily_resubmit: '修订重提',
  daily_approve: '审核通过',
  daily_return: '退回日报',
  report_preview: '预览报表',
  report_publish: '签发报表',
  report_view: '查看正式版',
  kb_view: '查看制度',
  oa_view: '查看办理记录',
  backup_create: '创建备份',
  backup_restore: '恢复备份',
  audit_export: '导出审计',
  model_mode_switch: '切换模型模式',
  rate_limited: '触发限流',
  data_import: '数据导入',
};

const RESULT_OPTIONS: Array<[string, string]> = [
  ['', '全部'],
  ['success', '成功'],
  ['denied', '已拒绝'],
  ['blocked', '已拦截'],
  ['failed', '失败'],
];

function resultTone(r: string): Tone {
  if (r === 'success') return 'success';
  if (r === 'denied' || r === 'blocked') return 'danger';
  if (r === 'failed') return 'warning';
  return 'neutral';
}

interface Filters {
  identity_id: string;
  action: string;
  result: string;
  from: string;
  to: string;
}
const EMPTY: Filters = { identity_id: '', action: '', result: '', from: '', to: '' };

function toQuery(f: Filters) {
  return {
    identity_id: f.identity_id || undefined,
    action: f.action || undefined,
    result: f.result || undefined,
    from: f.from ? `${f.from}T00:00:00+08:00` : undefined,
    to: f.to ? `${f.to}T23:59:59+08:00` : undefined,
  };
}

/** 按轨迹编号取回轨迹，在弹窗里展示 7 步时间线 */
export function TraceModal({ traceId, onClose }: { traceId: string | null; onClose: () => void }) {
  const st = useAsync<Trace | null>(() => (traceId ? api.trace(traceId).then((d) => unwrap<Trace>(d, 'trace')) : Promise.resolve(null)), [traceId]);
  return (
    <Modal open={!!traceId} title="执行轨迹" onClose={onClose} width={720}>
      {st.loading ? (
        <Loading text="正在读取轨迹…" />
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : st.data ? (
        <TraceTimeline trace={st.data} />
      ) : (
        <Empty title="没有找到这条轨迹" hint="轨迹可能已被清理，或不属于当前身份可看的范围。" />
      )}
    </Modal>
  );
}

export default function Audit() {
  const { toast } = useApp();
  const [draft, setDraft] = useState<Filters>(EMPTY);
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [page, setPage] = useState(1);
  const [traceId, setTraceId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<ApiError | null>(null);

  const st = useAsync(() => api.audit({ ...toQuery(filters), page, page_size: PAGE_SIZE }), [filters, page]);
  const rows = st.data?.items ?? [];
  const total = st.data?.total ?? 0;

  const apply = (f: Filters) => {
    setDraft(f);
    setFilters(f);
    setPage(1);
  };

  const doExport = async () => {
    setExporting(true);
    setExportError(null);
    try {
      await downloadAuditCsv(toQuery(filters));
      toast('已导出，导出动作本身也会记入审计', 'success');
    } catch (e) {
      setExportError(toApiError(e));
    } finally {
      setExporting(false);
    }
  };

  const set = (k: keyof Filters) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [k]: e.target.value }));

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title="审计"
        desc="谁在什么时候做了什么，都记在这里，只增不改。"
        actions={
          <Button variant="primary" icon={<Download size={16} aria-hidden />} loading={exporting} onClick={doExport}>
            导出 CSV
          </Button>
        }
      />
      {exportError ? <ErrorState error={exportError} compact /> : null}

      <Card title="筛选">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Field label="身份">
            <select className={inputCls} value={draft.identity_id} onChange={set('identity_id')}>
              {IDENTITY_OPTIONS.map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
          </Field>
          <Field label="动作">
            <select className={inputCls} value={draft.action} onChange={set('action')}>
              <option value="">全部</option>
              {Object.entries(AUDIT_ACTION_TEXT).map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
          </Field>
          <Field label="结果">
            <select className={inputCls} value={draft.result} onChange={set('result')}>
              {RESULT_OPTIONS.map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
          </Field>
          <Field label="开始日期">
            <input type="date" className={inputCls} value={draft.from} onChange={set('from')} />
          </Field>
          <Field label="结束日期">
            <input type="date" className={inputCls} value={draft.to} onChange={set('to')} />
          </Field>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={() => apply(draft)}>
            查询
          </Button>
          <Button onClick={() => apply(EMPTY)}>清空条件</Button>
          <span className="text-caption text-ink-2">快捷：</span>
          <Button size="sm" onClick={() => apply({ ...draft, result: 'denied' })}>
            只看已拒绝
          </Button>
          <Button size="sm" onClick={() => apply({ ...draft, result: 'blocked' })}>
            只看已拦截
          </Button>
        </div>
      </Card>

      <Card title="审计记录" pad={0}>
        {st.loading ? (
          <Loading />
        ) : st.error ? (
          <div className="p-4">
            <ErrorState error={st.error} onRetry={st.reload} />
          </div>
        ) : rows.length === 0 ? (
          <Empty title="没有符合条件的记录" hint="换个筛选条件试试，或点「清空条件」查看全部记录。" />
        ) : (
          <>
            <TableWrap>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>身份</th>
                  <th>动作</th>
                  <th>对象</th>
                  <th>结果</th>
                  <th>代码</th>
                  <th>摘要</th>
                  <th>轨迹</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={String(r.id)}>
                    <td className="whitespace-nowrap">{fmtTime(r.ts)}</td>
                    <td className="whitespace-nowrap">{r.identity_id ? (IDENTITY_TEXT[r.identity_id] ?? r.identity_id) : '—'}</td>
                    <td className="whitespace-nowrap">{AUDIT_ACTION_TEXT[r.action] ?? r.action}</td>
                    <td className="min-w-32 break-all text-caption">
                      {[r.object_type, r.object_id].filter(Boolean).join(' ') || '—'}
                    </td>
                    <td>
                      <Badge tone={resultTone(r.result)}>{RESULT_TEXT[r.result] ?? r.result}</Badge>
                    </td>
                    <td className="font-mono text-caption break-all">{r.code ?? ''}</td>
                    <td className="min-w-48 break-words">{r.summary ?? ''}</td>
                    <td>
                      {r.trace_id ? (
                        <Button size="sm" variant="ghost" icon={<Route size={12} aria-hidden />} onClick={() => setTraceId(r.trace_id ?? null)}>
                          看轨迹
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <Pager page={page} pageSize={PAGE_SIZE} total={total} onPage={setPage} />
          </>
        )}
      </Card>

      <TraceModal traceId={traceId} onClose={() => setTraceId(null)} />
    </div>
  );
}
