// 清洗报告（接口 7）：首次启动时三张原始表的清洗导入基线；另有增量导入入口。
import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { api } from '../api';
import type { CleaningReport, IncrementalReport } from '../api';
import { useApp } from '../app-context';
import { Badge, Button, Card, Empty, ErrorState, KV, Loading, Notice, PageHeader, Stat, TableWrap, fmtNum, fmtTime, toApiError, useAsync } from '../ui';

function Sha({ value }: { value?: string | null }) {
  if (!value) return <span className="text-ink-3">—</span>;
  return (
    <span className="font-mono text-caption break-all" title={value}>
      {value.slice(0, 16)}…
    </span>
  );
}

/** 元素结构未定：只挑出字符串/数字字段逐项显示 */
function plainFields(item: unknown): string {
  if (item === null || item === undefined) return '—';
  if (typeof item === 'string' || typeof item === 'number') return String(item);
  if (typeof item === 'object') {
    const parts: string[] = [];
    for (const [k, v] of Object.entries(item as Record<string, unknown>)) {
      if (typeof v === 'string' || typeof v === 'number') parts.push(`${k}：${v}`);
    }
    return parts.length ? parts.join('，') : '—';
  }
  return '—';
}

function IssueList({ label, list }: { label: string; list?: unknown[] }) {
  const items = Array.isArray(list) ? list : [];
  return (
    <div className="min-w-0">
      <div className="mb-1 flex flex-wrap items-center gap-2 text-body">
        <span className="font-semibold">{label}</span>
        {items.length === 0 ? <Badge tone="success">没有</Badge> : <Badge tone="warning">{items.length} 条</Badge>}
      </div>
      {items.length > 0 ? (
        <ul className="m-0 flex flex-col gap-1 pl-4 text-caption text-ink-2">
          {items.map((it, i) => (
            <li key={i} className="break-words">
              {plainFields(it)}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function lineText(l?: string | null): string {
  if (!l) return '—';
  return l === 'A' || l === 'B' ? `${l} 线` : l;
}

function incrementalSummary(r: IncrementalReport): string {
  const kept = r.mes?.existing_kept ?? [];
  const parts = [
    `新增日报 ${r.mes?.inserted?.length ?? 0} 条`,
    `新增应报日 ${r.calendar?.new ?? 0} 个`,
    `新增工单 ${r.erp?.new?.length ?? 0} 张`,
    `更新工单 ${r.erp?.updated?.length ?? 0} 张`,
  ];
  if (kept.length) parts.push(`系统里已有、不覆盖 ${kept.length} 条（其中 ${kept.filter((k) => k.differs).length} 条与原件数字不同）`);
  const doc = (d: { doc_id: string; version: string }) => `${d.doc_id} ${d.version}`;
  if (r.kb?.new?.length) parts.push(`新载入制度 ${r.kb.new.map(doc).join('、')}`);
  if (r.kb?.status_changed?.length) parts.push(`制度状态变更 ${r.kb.status_changed.map((d) => `${doc(d)}（${d.to === 'retired' ? '停用' : '启用'}）`).join('、')}`);
  const held = [...(r.kb?.skipped ?? []), ...(r.kb?.changed_ignored ?? [])];
  if (held.length) parts.push(`制度未载入 ${held.map((d) => `${doc(d)}（${d.reason ?? '原因未知'}）`).join('、')}`);
  return parts.join('，') + '。';
}

/** 增量导入：先预览会新增什么，确认后才写入；系统里已有的日报不会被覆盖 */
function IncrementalCard({ history, onDone }: { history: IncrementalReport[]; onDone: () => void }) {
  const { toast } = useApp();
  const [preview, setPreview] = useState<IncrementalReport | null>(null);
  const [busy, setBusy] = useState<'check' | 'apply' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (confirm: boolean) => {
    setBusy(confirm ? 'apply' : 'check');
    setError(null);
    try {
      const r = await api.importIncremental(confirm);
      if (confirm && r.applied) {
        toast(`增量导入完成：${incrementalSummary(r)}`);
        setPreview(null);
        onDone();
      } else {
        setPreview(r);
      }
    } catch (e) {
      const err = toApiError(e);
      setError(`${err.message}${err.nextStep ? ` ${err.nextStep}` : ''}`);
    } finally {
      setBusy(null);
    }
  };
  const pending = preview?.mes?.pending_review?.length ?? 0;
  return (
    <Card
      title="增量导入"
      desc="把新导出的「产线日报与应报日历」「ERP 工单计划」放进原件目录（替换同名文件）后，在这里把新增的数据合并进来。系统里已有的日报不会被覆盖。"
      actions={
        <Button size="sm" loading={busy === 'check'} disabled={busy !== null} onClick={() => void run(false)}>
          检查原件里的新增数据
        </Button>
      }
    >
      <div className="flex min-w-0 flex-col gap-3 text-body">
        {error ? <Notice tone="danger">{error}</Notice> : null}
        {preview ? (
          (preview.changes ?? 0) > 0 ? (
            <Notice tone="info" title="发现可导入的新增数据">
              <div className="flex flex-col gap-2">
                <span>{incrementalSummary(preview)}</span>
                {pending > 0 ? <span>其中 {pending} 条日报有疑点（缺数、编号不符等），导入后标为「待复核」。</span> : null}
                {preview.hint ? <span>{preview.hint}</span> : null}
                <span className="text-caption text-ink-2">建议先到「备份」页做一次手动备份，再确认导入。</span>
                <div>
                  <Button variant="primary" size="sm" loading={busy === 'apply'} disabled={busy !== null} onClick={() => void run(true)}>
                    确认导入
                  </Button>
                </div>
              </div>
            </Notice>
          ) : (
            <Notice tone="success">原件里没有新的数据。{(preview.mes?.existing_kept?.length ?? 0) > 0 ? incrementalSummary(preview) : ''}</Notice>
          )
        ) : null}
        {history.length > 0 ? (
          <div className="min-w-0">
            <div className="mb-1 font-semibold">增量导入记录</div>
            <ul className="m-0 flex flex-col gap-1 pl-4 text-caption text-ink-2">
              {history.map((h, i) => (
                <li key={i} className="break-words">
                  {fmtTime(h.imported_at)}：{incrementalSummary(h)}
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <span className="text-caption text-ink-3">还没有做过增量导入。</span>
        )}
      </div>
    </Card>
  );
}

export default function Cleaning() {
  const { go } = useApp();
  const { data, error, loading, reload } = useAsync<CleaningReport>(() => api.cleaningReport(), []);
  const [dupOpen, setDupOpen] = useState(false);

  const header = <PageHeader title="清洗报告" desc="首次启动时三张原始表是怎么清洗导入的。这里是导入当时的基线，不随后续补报变化。" />;
  if (loading) return (<div className="min-w-0">{header}<Loading /></div>);
  if (error) return (<div className="min-w-0">{header}<ErrorState error={error} onRetry={reload} /></div>);
  if (!data) {
    return (
      <div className="min-w-0">
        {header}
        <Card>
          <Empty title="还没有清洗报告" hint="数据可能还没导入。请到「系统健康」页查看自检结果，或稍后点「重试」。" action={<Button size="sm" onClick={reload}>重试</Button>} />
        </Card>
      </div>
    );
  }

  const mes = data.mes ?? {};
  const cal = data.calendar ?? {};
  const erp = data.erp ?? {};
  const sources = data.sources ?? [];
  const dups = mes.duplicate_rows ?? [];
  const zeros = mes.zero_value_kept ?? [];
  const kb = data.kb ?? [];
  const rules = data.rules ?? [];

  return (
    <div className="flex min-w-0 flex-col gap-4">
      {header}

      <IncrementalCard history={data.incremental ?? []} onDone={reload} />

      <Card title="原始文件" desc={`导入时间：${fmtTime(data.imported_at)}`} pad={0}>
        {sources.length === 0 ? (
          <Empty title="没有原始文件记录" hint="导入时没有记下文件信息。" />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th>文件名</th>
                <th>校验值</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.file}>
                  <td className="break-all">{s.file}</td>
                  <td>
                    <Sha value={s.sha256} />
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>

      <Card title="MES 产线日报">
        <div className="flex min-w-0 flex-col gap-4">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <Stat label="原始行数" value={fmtNum(mes.raw_rows)} />
            <Stat label="去掉完全重复" value={fmtNum(mes.exact_duplicates_removed)} />
            <Stat label="清洗后" value={fmtNum(mes.clean_rows)} tone="success" />
          </div>
          <div>
            <div className="mb-1 text-body font-semibold">取值归一</div>
            <KV
              items={[
                ['产线写法', `${fmtNum(mes.normalized?.line_id ?? 0)} 条`],
                ['状态写法', `${fmtNum(mes.normalized?.status ?? 0)} 条`],
                ['日期文本', `${fmtNum(mes.normalized?.date_text ?? 0)} 条`],
              ]}
            />
          </div>
          <div>
            <button
              type="button"
              onClick={() => setDupOpen((v) => !v)}
              aria-expanded={dupOpen}
              className="inline-flex cursor-pointer items-center gap-1 rounded-control border-0 bg-transparent p-0 text-body font-semibold text-ink hover:text-accent"
            >
              {dupOpen ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
              重复行清单（{dups.length} 行）
            </button>
            {dupOpen ? (
              dups.length === 0 ? (
                <div className="mt-1 text-caption text-ink-2">没有完全重复的行。</div>
              ) : (
                <div className="mt-2">
                  <TableWrap>
                    <thead>
                      <tr>
                        <th>原始行号</th>
                        <th>日报编号</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dups.map((d, i) => (
                        <tr key={`${d.raw_row ?? i}-${d.report_id ?? ''}`}>
                          <td>{d.raw_row ?? '—'}</td>
                          <td className="font-mono text-caption break-all">{d.report_id ?? '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </TableWrap>
                </div>
              )
            ) : null}
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <IssueList label="冲突" list={mes.conflicts} />
            <IssueList label="待复核" list={mes.pending_review} />
          </div>
          <div>
            <div className="mb-1 flex flex-wrap items-center gap-2 text-body">
              <span className="font-semibold">保留的零值记录</span>
              <Badge>{zeros.length} 条</Badge>
            </div>
            <div className="mb-1 text-caption text-ink-2">明确填写的 0 保留，例如保养日。</div>
            {zeros.length > 0 ? (
              <div className="flex flex-wrap gap-1">
                {zeros.map((z) => (
                  <span key={z} className="font-mono text-caption break-all">
                    <Badge>{z}</Badge>
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </Card>

      <Card title="应报日历（导入时刻）">
        <div className="flex min-w-0 flex-col gap-4">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Stat label="日历行数" value={fmtNum(cal.rows)} />
            <Stat label="应报" value={fmtNum(cal.required)} />
            <Stat label="已审核" value={fmtNum(cal.approved)} tone="success" />
            <Stat label="待审" value={fmtNum(cal.submitted)} />
            <Stat label="缺报" value={fmtNum(cal.missing)} tone={cal.missing ? 'danger' : undefined} />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="min-w-0">
              <div className="mb-1 text-body font-semibold">待审清单</div>
              {(cal.submitted_list ?? []).length === 0 ? (
                <div className="text-caption text-ink-2">导入时没有待审日报。</div>
              ) : (
                <ul className="m-0 flex list-none flex-col gap-1 p-0 text-body">
                  {(cal.submitted_list ?? []).map((s, i) => (
                    <li key={s.report_id ?? i} className="flex flex-wrap items-center gap-2">
                      <span>{s.date ?? '—'}</span>
                      <span>{lineText(s.line_id)}</span>
                      {s.report_id ? <Badge tone="info">{s.report_id}</Badge> : null}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="min-w-0">
              <div className="mb-1 text-body font-semibold">缺报清单</div>
              {(cal.missing_list ?? []).length === 0 ? (
                <div className="text-caption text-ink-2">导入时没有缺报。</div>
              ) : (
                <ul className="m-0 flex list-none flex-col gap-1 p-0 text-body">
                  {(cal.missing_list ?? []).map((m, i) => (
                    <li key={`${m.date}-${m.line_id}-${i}`} className="flex flex-wrap items-center gap-2">
                      <span>{m.date ?? '—'}</span>
                      <span>{lineText(m.line_id)}</span>
                      <Badge tone="danger">缺报</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-caption text-ink-2">
            <span>这里是导入那一刻的情况，当前缺报以「日报」页为准。</span>
            <Button size="sm" onClick={() => go('daily')}>
              去日报页
            </Button>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="ERP 工单">
          <div className="grid grid-cols-3 gap-2">
            <Stat label="行数" value={fmtNum(erp.rows)} />
            <Stat label="有效" value={fmtNum(erp.active)} tone="success" />
            <Stat label="已取消" value={fmtNum(erp.cancelled)} />
          </div>
        </Card>
        <Card title="办理流程">
          <Stat label="办理路由" value={`${fmtNum(data.oa_routes)} 条`} />
        </Card>
      </div>

      <Card title="制度" pad={0}>
        {kb.length === 0 ? (
          <Empty title="没有导入制度" hint="制度文件可能缺失，请到「系统健康」页查看自检结果。" />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th>制度编号</th>
                <th>版本</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {kb.map((d) => (
                <tr key={`${d.doc_id}-${d.version}`}>
                  <td className="font-mono text-caption break-all">{d.doc_id}</td>
                  <td>{d.version}</td>
                  <td>
                    {d.status === 'active' ? (
                      <Badge tone="success">现行</Badge>
                    ) : d.status === 'retired' ? (
                      <Badge>已停用</Badge>
                    ) : (
                      <Badge>{d.status ?? '—'}</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>

      <Card title="清洗规则">
        {rules.length === 0 ? (
          <div className="text-caption text-ink-2">没有记录清洗规则。</div>
        ) : (
          <ol className="m-0 flex flex-col gap-1 pl-6 text-body">
            {rules.map((r, i) => (
              <li key={i} className="break-words">
                {r}
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  );
}
