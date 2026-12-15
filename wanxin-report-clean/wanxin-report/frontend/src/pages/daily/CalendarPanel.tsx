// 应报与缺报（接口 8）：统计、缺报清单、按日期的小方块日历。
import { useState } from 'react';
import type { ApiError, CalendarData, CalendarItem } from '../../api';
import { CUTOFF } from './dates';
import { Badge, Button, Card, Empty, ErrorState, Loading, STATUS_TEXT, Stat, cx } from '../../ui';

const DOT: Record<string, string> = {
  approved: 'bg-success',
  submitted: 'bg-info',
  returned: 'bg-warning',
  draft: 'bg-ink-3',
  missing: 'bg-danger',
};
const LEGEND = ['approved', 'submitted', 'returned', 'draft', 'missing'];
const MISSING_PREVIEW = 40;

function Strip({ items }: { items: CalendarItem[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {items.map((it) => (
        <span
          key={`${it.line_id}-${it.date}`}
          title={`${it.date} ${it.line_id} 线：${STATUS_TEXT[it.state] ?? it.state}`}
          className={cx('h-3 w-3 rounded-control', DOT[it.state] ?? 'bg-neutral-soft')}
        />
      ))}
    </div>
  );
}

export function CalendarPanel({
  data,
  loading,
  error,
  onRetry,
  twoLines,
  onFill,
}: {
  data: CalendarData | null;
  loading: boolean;
  error: ApiError | null;
  onRetry: () => void;
  twoLines: boolean;
  /** 填报员「去补报」；主管不传 */
  onFill?: (date: string) => void;
}) {
  const [all, setAll] = useState(false);
  const items = (Array.isArray(data?.items) ? data.items : []).filter((i) => i && i.required !== false).sort((a, b) => a.date.localeCompare(b.date));
  const missing = items.filter((i) => i.state === 'missing');
  const s = data?.summary;
  const required = s?.required ?? items.length;
  const approved = s?.approved ?? items.filter((i) => i.state === 'approved').length;
  const miss = s?.missing ?? missing.length;
  const notApproved = s?.not_approved ?? items.filter((i) => i.state !== 'approved' && i.state !== 'missing').length;
  const shown = all ? missing : missing.slice(0, MISSING_PREVIEW);

  return (
    <Card title="应报与缺报" desc={`按所选日期范围统计；统计截止 ${CUTOFF}。`}>
      {loading && !data ? (
        <Loading />
      ) : error ? (
        <ErrorState error={error} onRetry={onRetry} />
      ) : items.length === 0 ? (
        <Empty title="这个日期范围内没有应报日" hint="换一个日期范围试试，比如点上方「全部（06-01 起）」。" />
      ) : (
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="应报" value={required} sub="份" />
            <Stat label="已通过" value={approved} sub="份" tone="success" />
            <Stat label="缺报" value={miss} sub="份，还没有任何记录" tone="danger" />
            <Stat label="未通过" value={notApproved} sub="份，草稿 / 待审 / 退回" tone="warning" />
          </div>

          <div>
            <div className="mb-2 text-body font-semibold">缺报清单</div>
            {missing.length === 0 ? (
              <div className="text-body text-success">这段时间没有缺报。</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {shown.map((m) => (
                  <span key={`${m.line_id}-${m.date}`} className="inline-flex items-center gap-1">
                    <Badge tone="danger">
                      {m.date} · {m.line_id} 线
                    </Badge>
                    {onFill ? (
                      <Button size="sm" variant="ghost" className="text-accent" onClick={() => onFill(m.date)}>
                        去补报
                      </Button>
                    ) : null}
                  </span>
                ))}
                {missing.length > MISSING_PREVIEW ? (
                  <Button size="sm" variant="ghost" onClick={() => setAll((v) => !v)}>
                    {all ? '收起' : `展开全部 ${missing.length} 条`}
                  </Button>
                ) : null}
              </div>
            )}
          </div>

          <div>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-body font-semibold">按日期看（每格一个应报日，鼠标停在格子上看日期）</span>
              <span className="flex flex-wrap items-center gap-3 text-caption text-ink-2">
                {LEGEND.map((k) => (
                  <span key={k} className="inline-flex items-center gap-1">
                    <span className={cx('h-3 w-3 rounded-control', DOT[k])} aria-hidden />
                    {STATUS_TEXT[k]}
                  </span>
                ))}
              </span>
            </div>
            {twoLines ? (
              <div className="flex flex-col gap-2">
                {(['A', 'B'] as const).map((l) => (
                  <div key={l} className="flex min-w-0 items-start gap-2">
                    <span className="w-10 shrink-0 text-caption text-ink-2">{l} 线</span>
                    <div className="min-w-0 flex-1">
                      <Strip items={items.filter((i) => i.line_id === l)} />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <Strip items={items} />
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
