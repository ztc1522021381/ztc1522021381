// 办理记录：OA 办理留痕（接口 27）、轨迹查看（接口 29）、办理流程路由（接口 26）。
import { useState } from 'react';
import { ChevronDown, ChevronRight, Route, Search } from 'lucide-react';
import { api, unwrap } from '../api';
import type { OaRecord, OaRoute, Trace } from '../api';
import { useApp } from '../app-context';
import { ExportButton } from '../components/ExportButton';
import { TraceTimeline } from '../components/TraceTimeline';
import {
  ACTION_TEXT,
  Badge,
  Button,
  Card,
  Empty,
  ErrorState,
  Loading,
  Modal,
  OBJECT_TEXT,
  PageHeader,
  Pager,
  RESULT_TEXT,
  ROLE_TEXT,
  STATUS_TEXT,
  TableWrap,
  cx,
  fmtTime,
  inputCls,
  useAsync,
  Seg,
} from '../ui';

const PAGE_SIZE = 50;

const ACTOR_TEXT: Record<string, string> = { line_a: 'A 线填报员', line_b: 'B 线填报员', supervisor: '生产主管', manager: '管理人员' };

function statusLabel(s?: string | null): string {
  if (!s) return '—';
  return STATUS_TEXT[s] ?? (s === 'published' ? '已签发' : s);
}

function firstStr(o: Record<string, unknown>, keys: string[]): string {
  for (const k of keys) {
    const v = o[k];
    if (typeof v === 'string' && v.trim()) return v;
  }
  return '';
}

function TraceModal({ traceId, onClose }: { traceId: string; onClose: () => void }) {
  const st = useAsync(() => api.trace(traceId), [traceId]);
  const trace = st.data ? unwrap<Trace>(st.data, 'trace') : null;
  return (
    <Modal open title="执行轨迹（7 步）" onClose={onClose} width={640}>
      {st.loading ? (
        <Loading text="正在读取执行轨迹…" />
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : trace ? (
        <TraceTimeline trace={{ ...trace, trace_id: trace.trace_id ?? traceId }} />
      ) : (
        <Empty title="没有找到这次办理的轨迹" hint="轨迹可能已不在保留范围内。可以关闭后换一条记录查看。" />
      )}
    </Modal>
  );
}

function RoutesCard() {
  const [open, setOpen] = useState(false);
  return (
    <Card
      title={
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="inline-flex cursor-pointer items-center gap-2 border-0 bg-transparent p-0 text-card-title font-semibold text-ink"
        >
          {open ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
          <Route size={16} aria-hidden />
          办理规则（6 条）
        </button>
      }
      desc="谁能对哪类对象做什么、状态怎么变化，由这几条规则固定。"
      pad={0}
    >
      {open ? <RoutesTable /> : null}
    </Card>
  );
}

function RoutesTable() {
  const st = useAsync(() => api.oaRoutes(), []);
  if (st.loading) return <Loading text="正在读取办理流程…" />;
  if (st.error)
    return (
      <div className="p-4">
        <ErrorState error={st.error} onRetry={st.reload} />
      </div>
    );
  const routes: OaRoute[] = st.data ?? [];
  if (!routes.length) return <Empty title="暂时没有办理流程配置" hint="服务没有返回规则清单，可稍后点开重试。" />;
  return (
    <TableWrap>
      <thead>
        <tr>
          <th>动作</th>
          <th>办理角色</th>
          <th>对象类型</th>
          <th>业务操作</th>
          <th>状态变化</th>
        </tr>
      </thead>
      <tbody>
        {routes.map((r, i) => {
          const o = r as Record<string, unknown>;
          const op = firstStr(o, ['description', 'operation', 'label', 'name', 'business_op']);
          const from = firstStr(o, ['from_status']);
          const to = firstStr(o, ['to_status']);
          const transition = firstStr(o, ['transition']);
          const change = from || to ? `${from ? statusLabel(from) : '—'} → ${to ? statusLabel(to) : '—'}` : transition || '—';
          return (
            <tr key={`${r.action}-${r.object_type}-${i}`}>
              <td className="whitespace-nowrap">{ACTION_TEXT[r.action] ?? r.action ?? '—'}</td>
              <td className="whitespace-nowrap">{ROLE_TEXT[r.actor_role] ?? r.actor_role ?? '—'}</td>
              <td className="whitespace-nowrap">{OBJECT_TEXT[r.object_type] ?? r.object_type ?? '—'}</td>
              <td className="min-w-40 break-words">{op || '—'}</td>
              <td className="min-w-32 break-words">{change}</td>
            </tr>
          );
        })}
      </tbody>
    </TableWrap>
  );
}

export default function OaRecords() {
  const { role, params } = useApp();
  const isFiller = role === 'filler';
  const [objectType, setObjectType] = useState(isFiller ? 'daily' : '');
  const [action, setAction] = useState('');
  const [idInput, setIdInput] = useState(params.object_id ?? '');
  const [objectId, setObjectId] = useState(params.object_id ?? '');
  const [effective, setEffective] = useState<'true' | 'all'>('true');
  const [page, setPage] = useState(1);
  const [traceId, setTraceId] = useState<string | null>(null);

  const st = useAsync(
    () =>
      api.oaRecords({
        object_type: objectType || undefined,
        object_id: objectId || undefined,
        action: action || undefined,
        effective,
        page,
        page_size: PAGE_SIZE,
      }),
    [objectType, objectId, action, effective, page],
  );

  const typeOptions: Array<[string, string]> = isFiller
    ? [['daily', '日报']]
    : [
        ['', '全部'],
        ['daily', '日报'],
        ['weekly', '周报'],
        ['monthly', '月报'],
      ];
  const actionOptions: Array<[string, string]> = [
    ['', '全部'],
    ['submit', '提交'],
    ['resubmit', '修订重提'],
    ['approve', '审核通过'],
    ['return', '退回'],
    ...(isFiller ? [] : ([['publish', '签发']] as Array<[string, string]>)),
  ];

  const applyId = () => {
    setPage(1);
    setObjectId(idInput.trim());
  };

  const items: OaRecord[] = st.data?.items ?? [];
  const total = st.data?.total ?? items.length;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title="办理记录"
        desc={isFiller ? '这里只有本线日报的办理记录。' : '所有提交、审核、退回、签发的办理记录，只增不改。'}
        actions={
          <ExportButton
            path="/oa/records"
            query={{ object_type: objectType || undefined, object_id: objectId || undefined, action: action || undefined, effective, format: 'xlsx' }}
            filename={`办理记录_${new Date().toISOString().slice(0, 10)}.xlsx`}
          />
        }
      />

      <Card pad={16}>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-caption text-ink-2">对象类型</span>
            <select
              className={cx(inputCls, 'w-32')}
              value={objectType}
              onChange={(e) => {
                setPage(1);
                setObjectType(e.target.value);
              }}
            >
              {typeOptions.map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-caption text-ink-2">动作</span>
            <select
              className={cx(inputCls, 'w-32')}
              value={action}
              onChange={(e) => {
                setPage(1);
                setAction(e.target.value);
              }}
            >
              {actionOptions.map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <label className="flex min-w-0 flex-1 basis-48 flex-col gap-1">
            <span className="text-caption text-ink-2">对象编号</span>
            <input
              className={inputCls}
              placeholder="如日报编号，回车查询"
              value={idInput}
              onChange={(e) => setIdInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') applyId();
              }}
            />
          </label>
          <Button variant="primary" icon={<Search size={16} aria-hidden />} onClick={applyId}>
            查询
          </Button>
          <Seg
            label="生效范围"
            value={effective}
            options={[
              ['true', '只看生效的'],
              ['all', '全部（含被拒绝的）'],
            ]}
            onChange={(v) => {
              setPage(1);
              setEffective(v);
            }}
          />
        </div>
      </Card>

      <Card pad={0}>
        {st.loading ? (
          <Loading text="正在读取办理记录…" />
        ) : st.error ? (
          <div className="p-4">
            <ErrorState error={st.error} onRetry={st.reload} />
          </div>
        ) : items.length === 0 ? (
          <Empty title="还没有办理记录" hint="提交或审核一份日报后，这里会出现记录。首次导入的 260 份日报没有办理记录。" />
        ) : (
          <>
            <TableWrap>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>办理编号</th>
                  <th>动作</th>
                  <th>办理人</th>
                  <th>对象</th>
                  <th>状态变化</th>
                  <th>结果</th>
                  <th>说明</th>
                  <th>轨迹</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => {
                  const ok = r.result === 'success';
                  const dim = r.effective === false;
                  const isPublish = r.action === 'publish' || r.object_type === 'weekly' || r.object_type === 'monthly';
                  return (
                    <tr key={r.oa_id} className={dim ? 'text-ink-3' : undefined}>
                      <td className="whitespace-nowrap">{fmtTime(r.created_at)}</td>
                      <td className="font-mono text-caption whitespace-nowrap">{r.oa_id}</td>
                      <td className="whitespace-nowrap">{ACTION_TEXT[r.action] ?? r.action}</td>
                      <td className="whitespace-nowrap">{ACTOR_TEXT[r.actor_id] ?? r.actor_id ?? '—'}</td>
                      <td className="min-w-32">
                        <div>{OBJECT_TEXT[r.object_type] ?? r.object_type}</div>
                        <div className="font-mono text-caption break-all">{r.object_id}</div>
                      </td>
                      <td className="min-w-32 break-words">
                        {isPublish && r.report_version
                          ? `签发 ${r.report_version}`
                          : r.from_status || r.to_status
                            ? `${statusLabel(r.from_status)} → ${statusLabel(r.to_status)}`
                            : '—'}
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          <Badge tone={ok ? 'success' : r.result === 'denied' || r.result === 'blocked' ? 'danger' : 'warning'}>
                            {RESULT_TEXT[r.result] ?? r.result}
                          </Badge>
                          {dim ? <Badge tone="neutral">未生效</Badge> : null}
                        </div>
                      </td>
                      <td className="min-w-48 break-words">
                        <div>{r.message || '—'}</div>
                        {r.reason ? <div className="mt-1 text-caption">理由：{r.reason}</div> : null}
                      </td>
                      <td>
                        {r.trace_id ? (
                          <Button size="sm" variant="ghost" onClick={() => setTraceId(r.trace_id ?? null)}>
                            看轨迹
                          </Button>
                        ) : (
                          <span className="text-caption text-ink-3">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
            <Pager page={page} pageSize={PAGE_SIZE} total={total} onPage={setPage} />
          </>
        )}
      </Card>

      <RoutesCard />

      {traceId ? <TraceModal traceId={traceId} onClose={() => setTraceId(null)} /> : null}
    </div>
  );
}
