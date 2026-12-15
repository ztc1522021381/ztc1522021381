// 报表纸面：预览水印 / 正式版标识、ERP 与 MES 两栏分列、覆盖情况、分线明细。
import { useState } from 'react';
import type { JSX, ReactNode } from 'react';
import { BadgeCheck, ChevronDown, ChevronRight, Eye } from 'lucide-react';
import type { CoverageBlock, ErpBlock, MesBlock, PublishedMeta, ReportSnapshot } from '../api';
import { Badge, Notice, PartialBadge, Stat, StatusBadge, TableWrap, cx, fmtNum, fmtTime, rateText, scopeText, typeText } from '../ui';

/** 纯 CSS 斜排重复水印：不拦截点击，不影响阅读 */
function Watermark({ text, official }: { text: string; official: boolean }) {
  const cells = Array.from({ length: 240 }, (_, i) => i);
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden select-none">
      <div
        className={cx('absolute flex flex-wrap content-start gap-x-16 gap-y-12 text-card-title font-semibold whitespace-nowrap', official ? 'text-success' : 'text-warning')}
        style={{ inset: '-50%', transform: 'rotate(-24deg)', opacity: 0.07 }}
      >
        {cells.map((i) => (
          <span key={i}>{text}</span>
        ))}
      </div>
    </div>
  );
}

function Fold({ label, ids }: { label: string; ids: string[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex cursor-pointer items-center gap-1 rounded-control border-0 bg-transparent p-0 text-caption text-accent hover:underline"
      >
        {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
        {label}（{ids.length} 个）
      </button>
      {open ? (
        <div className="mt-1 flex flex-wrap gap-1">
          {ids.map((id) => (
            <span key={id} className="rounded-control border border-line bg-surface px-1 font-mono text-caption text-ink-2 break-all">
              {id}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Qty({ label, v }: { label: string; v?: number }) {
  return (
    <div className="min-w-0 rounded-control border border-line bg-surface px-2 py-1">
      <div className="text-caption text-ink-2">{label}</div>
      <div className="text-card-title font-semibold break-words">{v === undefined || v === null ? '—' : `${fmtNum(v)} 件`}</div>
    </div>
  );
}

function Panel({ title, children, foot }: { title: string; children: ReactNode; foot?: string }) {
  return (
    <section className="flex min-w-0 flex-col rounded-card border border-line bg-surface-alt p-4">
      <h3 className="m-0 mb-3 text-card-title font-semibold text-ink">{title}</h3>
      <div className="min-w-0 flex-1">{children}</div>
      {foot ? <div className="mt-3 text-caption text-ink-3 break-words">来源：{foot}</div> : null}
    </section>
  );
}

function lineText(l?: string): string {
  return l === 'A' || l === 'B' ? `${l} 线` : (l ?? '—');
}

function CoverageList({ title, items }: { title: string; items: CoverageBlock['missing_items'] | CoverageBlock['not_approved_items'] }) {
  if (items === undefined || items === null) return null;
  if (typeof items === 'number') {
    return (
      <div className="text-caption text-ink-2">
        {title}：{items} 条（明细不在此处展示）
      </div>
    );
  }
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <div className="min-w-0">
      <div className="mb-1 text-caption font-semibold text-ink-2">{title}</div>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {items.map((it, i) => {
          const o = it as { report_id?: string; date?: string; line_id?: string; status?: string };
          return (
            <li key={`${o.report_id ?? ''}${o.date ?? ''}${o.line_id ?? ''}${i}`} className="flex flex-wrap items-center gap-2 text-body">
              <span>{o.date ?? '—'}</span>
              <span className="text-ink-2">{lineText(o.line_id)}</span>
              {o.report_id ? <span className="font-mono text-caption text-ink-2 break-all">{o.report_id}</span> : null}
              <StatusBadge status={o.status ?? 'missing'} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ByLineTable({ rows }: { rows: NonNullable<ReportSnapshot['by_line']> }) {
  return (
    <TableWrap>
      <thead>
        <tr>
          <th>范围</th>
          <th>ERP 工单数</th>
          <th>ERP 订单量</th>
          <th>计划量</th>
          <th>完工量</th>
          <th>检验量</th>
          <th>合格量</th>
          <th>计划完成率</th>
          <th>检验合格率</th>
          <th>已通过 / 应报</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => {
          const erp: ErpBlock = r.erp ?? {};
          const mes: MesBlock = r.mes ?? {};
          const cov: CoverageBlock = r.coverage ?? {};
          return (
            <tr key={`${r.scope}${i}`}>
              <td className="whitespace-nowrap">{scopeText(r.scope)}</td>
              <td>{fmtNum(erp.active_due_orders)}</td>
              <td>{fmtNum(erp.order_qty)}</td>
              <td>{fmtNum(mes.planned_qty)}</td>
              <td>{fmtNum(mes.completed_qty)}</td>
              <td>{fmtNum(mes.inspected_qty)}</td>
              <td>{fmtNum(mes.qualified_qty)}</td>
              <td>{rateText(mes.plan_completion_rate)}</td>
              <td>{rateText(mes.inspection_pass_rate)}</td>
              <td className="whitespace-nowrap">
                {fmtNum(cov.approved)} / {fmtNum(cov.required)}
              </td>
            </tr>
          );
        })}
      </tbody>
    </TableWrap>
  );
}

export function ReportSheet(props: { snapshot: ReportSnapshot; published?: PublishedMeta | null; compact?: boolean }): JSX.Element {
  const { snapshot, published, compact } = props;
  const s = snapshot ?? ({} as ReportSnapshot);
  const isOfficial = !!published;
  const isPreview = !isOfficial && s.is_preview !== false;
  const erp: ErpBlock = s.erp ?? {};
  const mes: MesBlock = s.mes ?? {};
  const cov: CoverageBlock = s.coverage ?? {};
  const markText = isOfficial ? `正式版 ${published?.version ?? ''}` : isPreview ? '预览，未签发' : '';
  const orderIds = Array.isArray(erp.order_ids) ? erp.order_ids : [];
  const reportIds = Array.isArray(mes.report_ids) ? mes.report_ids : [];
  const byLine = Array.isArray(s.by_line) ? s.by_line : [];

  return (
    <article
      className={cx(
        '@container relative min-w-0 overflow-hidden rounded-card border-2 bg-surface shadow-card',
        isOfficial ? 'border-solid border-success' : isPreview ? 'border-dashed border-warning' : 'border-solid border-line',
      )}
    >
      {markText ? <Watermark text={markText} official={isOfficial} /> : null}

      {isOfficial ? (
        <div className="relative flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-success/30 bg-success-soft px-4 py-2 text-body text-ink">
          <span className="inline-flex items-center gap-1 font-semibold text-success">
            <BadgeCheck size={16} aria-hidden />
            正式版 {published?.version}
          </span>
          <span className="font-mono text-caption break-all">{published?.report_no}</span>
          {published?.publisher_name ? <span className="text-caption text-ink-2">发布人：{published.publisher_name}</span> : null}
          <span className="text-caption text-ink-2">发布时间：{fmtTime(published?.published_at)}</span>
          {published?.oa_record_id ? <span className="text-caption text-ink-2 break-all">办理记录：{published.oa_record_id}</span> : null}
        </div>
      ) : isPreview ? (
        <div
          className="relative flex flex-wrap items-center gap-2 border-b border-warning/40 bg-warning-soft px-4 py-2 text-body font-semibold text-warning"
          style={{
            backgroundImage: 'repeating-linear-gradient(135deg, transparent 0 12px, rgba(157,93,0,0.08) 12px 24px)',
          }}
        >
          <Eye size={16} aria-hidden />
          预览，未签发
          <span className="text-caption font-normal text-ink-2">数字仅供核对，签发后才是正式版</span>
        </div>
      ) : null}

      <div className="relative flex flex-col gap-4 p-4 md:p-6">
        {/* 头部 */}
        <header className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="m-0 min-w-0 text-page-title font-semibold text-ink break-words">
              {typeText(s.type)} · {s.period_start ?? '—'} 至 {s.period_end ?? '—'}
            </h2>
            <Badge tone="info">{scopeText(s.scope)}</Badge>
            {s.partial ? <PartialBadge label={s.partial_label} /> : null}
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-caption text-ink-2">
            {s.period_key ? <span className="font-mono">{s.period_key}</span> : null}
            {s.truncated_by_cutoff ? <span className="text-warning">本期跨过统计截止日，只统计到 {s.effective_end ?? s.cutoff_date ?? '—'}</span> : null}
          </div>
        </header>

        {/* ERP 与 MES 两栏 */}
        <div className="flex flex-col gap-2">
          <div className="grid min-w-0 grid-cols-1 gap-4 @3xl:grid-cols-2">
            <Panel title="ERP 工单计划（按交期）" foot={s.sources?.erp}>
              <div className="grid grid-cols-2 gap-2">
                <Qty label="在期有效工单数" v={erp.active_due_orders} />
                <div className="min-w-0 rounded-control border border-line bg-surface px-2 py-1">
                  <div className="text-caption text-ink-2">订单数量合计</div>
                  <div className="text-card-title font-semibold">{erp.order_qty === undefined ? '—' : `${fmtNum(erp.order_qty)} 件`}</div>
                </div>
              </div>
              {!compact && orderIds.length > 0 ? <Fold label="查看工单编号" ids={orderIds} /> : null}
            </Panel>
            <Panel title="MES 生产实绩（已通过审核的日报）" foot={s.sources?.mes}>
              <div className="grid grid-cols-2 gap-2 @xl:grid-cols-4 @3xl:grid-cols-2 @[60rem]:grid-cols-4">
                <Qty label="计划量" v={mes.planned_qty} />
                <Qty label="完工量" v={mes.completed_qty} />
                <Qty label="检验量" v={mes.inspected_qty} />
                <Qty label="合格量" v={mes.qualified_qty} />
              </div>
              <div className="mt-3 grid grid-cols-1 gap-2 @sm:grid-cols-2">
                <div className="min-w-0 rounded-control border border-accent/30 bg-surface px-3 py-2">
                  <div className="text-caption text-ink-2">计划完成率</div>
                  <div className="text-page-title font-semibold text-accent">{rateText(mes.plan_completion_rate)}</div>
                  <div className="text-caption text-ink-3">完工总量 ÷ 计划总量</div>
                </div>
                <div className="min-w-0 rounded-control border border-accent/30 bg-surface px-3 py-2">
                  <div className="text-caption text-ink-2">检验合格率</div>
                  <div className="text-page-title font-semibold text-accent">{rateText(mes.inspection_pass_rate)}</div>
                  <div className="text-caption text-ink-3">合格总量 ÷ 检验总量</div>
                </div>
              </div>
              {!compact && reportIds.length > 0 ? <Fold label="查看纳入的日报编号" ids={reportIds} /> : null}
            </Panel>
          </div>
          <div className="text-center text-caption text-ink-3">ERP 与 MES 分开列示，不混算</div>
        </div>

        {/* 完成度一览：进度条的长度按数量算，旁边的百分比仍是后端算好的那个数 */}
        {!compact ? (
          <section className="flex min-w-0 flex-col gap-2">
            <h3 className="m-0 text-card-title font-semibold text-ink">完成度一览</h3>
            <div className="grid grid-cols-1 gap-x-6 gap-y-3 rounded-control border border-accent/30 bg-surface px-4 py-3 @lg:grid-cols-3">
              <Meter label="计划完成率" value={rateText(mes.plan_completion_rate)} part={mes.completed_qty} whole={mes.planned_qty} detail={`完工 ${fmtNum(mes.completed_qty)} / 计划 ${fmtNum(mes.planned_qty)} 件`} />
              <Meter label="检验合格率" value={rateText(mes.inspection_pass_rate)} part={mes.qualified_qty} whole={mes.inspected_qty} detail={`合格 ${fmtNum(mes.qualified_qty)} / 检验 ${fmtNum(mes.inspected_qty)} 件`} />
              <Meter label="日报审核进度" value={`${fmtNum(cov.approved)} / ${fmtNum(cov.required)} 份`} part={cov.approved} whole={cov.required} detail="已通过审核的日报 / 应报日报" />
            </div>
            <QtyChart groups={s.scope === 'ALL' && byLine.length > 0 ? byLine.map((r) => ({ name: scopeText(r.scope), mes: r.mes ?? {} })) : [{ name: scopeText(s.scope), mes }]} />
          </section>
        ) : null}

        {/* 覆盖情况 */}
        <section className="flex min-w-0 flex-col gap-2">
          <h3 className="m-0 text-card-title font-semibold text-ink">覆盖情况</h3>
          <div className="grid grid-cols-2 gap-2 @lg:grid-cols-4">
            <Stat label="应报" value={fmtNum(cov.required)} />
            <Stat label="已通过" value={fmtNum(cov.approved)} tone="success" />
            <Stat label="未报" value={fmtNum(cov.missing)} tone={cov.missing ? 'danger' : undefined} />
            <Stat label="未通过" value={fmtNum(cov.not_approved)} tone={cov.not_approved ? 'warning' : undefined} />
          </div>
          {s.partial ? (
            <Notice tone="warning">
              本期为部分数据：应报 {fmtNum(cov.required)} 份，已通过 {fmtNum(cov.approved)} 份。汇总只含已通过审核的日报。
            </Notice>
          ) : null}
          {!compact ? (
            <div className="grid min-w-0 grid-cols-1 gap-3 @3xl:grid-cols-2">
              <CoverageList title="未报清单" items={cov.missing_items} />
              <CoverageList title="未通过清单" items={cov.not_approved_items} />
            </div>
          ) : null}
        </section>

        {/* 分线明细 */}
        {!compact && s.scope === 'ALL' && byLine.length > 0 ? (
          <section className="flex min-w-0 flex-col gap-2">
            <h3 className="m-0 text-card-title font-semibold text-ink">分线明细</h3>
            <div className="rounded-control border border-line">
              <ByLineTable rows={byLine} />
            </div>
          </section>
        ) : null}

        {/* 底部 */}
        <footer className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3 text-caption text-ink-3">
          {s.sources?.policy ? <span className="break-words">口径依据：{s.sources.policy}</span> : null}
          {s.cutoff_date ? <span>统计截止日：{s.cutoff_date}</span> : null}
          {s.generated_at ? <span>生成时间：{fmtTime(s.generated_at)}</span> : null}
          {s.snapshot_sha256 ? (
            <span title={s.snapshot_sha256}>
              快照校验值：<span className="font-mono">{s.snapshot_sha256.slice(0, 12)}</span>
            </span>
          ) : null}
        </footer>
      </div>
    </article>
  );
}

export default ReportSheet;

// 一条进度条：最长 100%，分母为 0 或没有数据时画空条。
function Meter({ label, value, part, whole, detail }: { label: string; value: string; part?: number | null; whole?: number | null; detail: string }) {
  const pct = typeof part === 'number' && typeof whole === 'number' && whole > 0 ? Math.max(0, Math.min(100, (part / whole) * 100)) : 0;
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-caption text-ink-2">{label}</span>
        <span className="font-semibold text-accent">{value}</span>
      </div>
      <div className="mt-1 h-2.5 overflow-hidden rounded-full bg-accent/15" role="img" aria-label={`${label} ${value}`}>
        <div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} />
      </div>
      <div className="mt-1 text-caption text-ink-3">{detail}</div>
    </div>
  );
}

// 生产数量对比：每个范围四根柱子（计划、完工、检验、合格），柱高按本图里的最大值等比缩放，数字就是报表里的那几个数。
const QTY_SERIES: { name: string; cls: string; get: (m: MesBlock) => number | null | undefined }[] = [
  { name: '计划', cls: 'bg-ink-3/40', get: (m) => m.planned_qty },
  { name: '完工', cls: 'bg-accent', get: (m) => m.completed_qty },
  { name: '检验', cls: 'bg-accent/50', get: (m) => m.inspected_qty },
  { name: '合格', cls: 'bg-accent/75', get: (m) => m.qualified_qty },
];
function QtyChart({ groups }: { groups: { name: string; mes: MesBlock }[] }) {
  const num = (v?: number | null) => (typeof v === 'number' && v > 0 ? v : 0);
  const max = Math.max(1, ...groups.flatMap((g) => QTY_SERIES.map((q) => num(q.get(g.mes)))));
  return (
    <div className="rounded-control border border-accent/30 bg-surface px-4 py-3">
      <div className="text-caption text-ink-2">生产数量对比（件）</div>
      <div className="mt-2 flex items-end justify-around gap-6">
        {groups.map((g) => (
          <div key={g.name} className="flex min-w-0 flex-1 flex-col items-center gap-1">
            <div className="flex h-36 w-full items-end justify-center gap-2">
              {QTY_SERIES.map((q) => {
                const v = num(q.get(g.mes));
                return (
                  <div key={q.name} className="flex h-full w-12 flex-col items-center justify-end gap-1">
                    <span className="text-caption text-ink-2">{fmtNum(v)}</span>
                    <div className={cx('w-full rounded-t-sm', q.cls)} style={{ height: `${(v / max) * 70}%` }} />
                    <span className="text-caption text-ink-3">{q.name}</span>
                  </div>
                );
              })}
            </div>
            <div className="text-caption font-semibold text-ink">{g.name}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
