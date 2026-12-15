// 日报详情（接口 10）：日报卡 + 关键信息 + 退回意见 + 办理记录时间线。
import { api, unwrap } from '../../api';
import type { DailyReport, OaRecord } from '../../api';
import { ACTION_TEXT, Badge, DailyCard, Empty, ErrorState, KV, Loading, Modal, Notice, RESULT_TEXT, SOURCE_TEXT, STATUS_TEXT, cx, fmtTime, useAsync } from '../../ui';

export function DetailModal({ reportId, onClose }: { reportId: string; onClose: () => void }) {
  const st = useAsync(() => api.dailyDetail(reportId), [reportId]);
  const r = st.data ? unwrap<DailyReport & { oa_records?: OaRecord[] }>(st.data, 'report') : null;
  const outer = st.data as { oa_records?: unknown } | null;
  const recs: OaRecord[] = Array.isArray(r?.oa_records) ? r.oa_records : Array.isArray(outer?.oa_records) ? (outer.oa_records as OaRecord[]) : [];
  const source = r?.source ?? '';

  return (
    <Modal open title={`日报详情 ${reportId}`} onClose={onClose} width={640}>
      {st.loading ? (
        <Loading />
      ) : st.error ? (
        <ErrorState error={st.error} onRetry={st.reload} />
      ) : !r ? (
        <Empty title="没有找到这份日报" hint="它可能已被删除或不属于你可以查看的范围。请关闭弹窗后刷新列表。" />
      ) : (
        <div className="flex flex-col gap-4">
          <DailyCard report={r} title="日报内容" />
          <KV
            items={[
              ['来源', SOURCE_TEXT[source] ?? (source || '—')],
              ['提交时间', fmtTime(r.submitted_at)],
              ['审核时间', fmtTime(r.reviewed_at)],
              ['审核人', r.reviewed_by || '—'],
              ['更新时间', fmtTime(r.updated_at)],
            ]}
          />
          {r.return_reason ? (
            <Notice tone="warning" title="退回意见">
              {r.return_reason}
            </Notice>
          ) : null}
          <div>
            <h3 className="m-0 mb-2 text-card-title font-semibold">办理记录</h3>
            {recs.length === 0 ? (
              <div className="rounded-control border border-line bg-surface-alt px-3 py-2 text-body text-ink-2">
                {source === 'mes_import' ? '这份日报来自首次导入，没有办理记录。' : '这份日报还没有办理记录（提交、审核、退回后会在这里留痕）。'}
              </div>
            ) : (
              <ol className="m-0 list-none p-0">
                {recs.map((o, i) => (
                  <li key={o.oa_id ?? i} className="relative flex gap-3 pb-3 last:pb-0">
                    {i < recs.length - 1 ? <span className="absolute top-4 bottom-0 left-[5px] w-px bg-line" aria-hidden /> : null}
                    <span className={cx('z-10 mt-1 h-3 w-3 shrink-0 rounded-full', o.result === 'success' ? 'bg-success' : 'bg-warning')} aria-hidden />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="text-body font-semibold">{ACTION_TEXT[o.action] ?? o.action}</span>
                        <Badge tone={o.result === 'success' ? 'success' : 'warning'}>{RESULT_TEXT[o.result] ?? o.result}</Badge>
                        <span className="text-caption text-ink-3">{fmtTime(o.created_at)}</span>
                      </div>
                      <div className="mt-1 text-caption text-ink-2 break-words">
                        办理人 {o.actor_id || '—'}
                        {o.from_status || o.to_status
                          ? ` · ${STATUS_TEXT[o.from_status ?? ''] ?? o.from_status ?? '—'} → ${STATUS_TEXT[o.to_status ?? ''] ?? o.to_status ?? '—'}`
                          : ''}
                      </div>
                      {o.reason ? <div className="mt-1 text-caption text-warning break-words">理由：{o.reason}</div> : null}
                      {o.message ? <div className="mt-1 text-caption text-ink-2 break-words">{o.message}</div> : null}
                      <div className="mt-1 font-mono text-caption text-ink-3 break-all">编号 {o.oa_id}</div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
