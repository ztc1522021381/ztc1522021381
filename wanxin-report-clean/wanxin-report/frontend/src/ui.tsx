// 基础组件与文案字典：按 DESIGN.md 实现，全站共用。
import { useCallback, useEffect, useRef, useState } from 'react';
import type { ButtonHTMLAttributes, DependencyList, ReactNode } from 'react';
import { AlertCircle, CheckCircle2, Inbox, Info, Loader2, RefreshCw, TriangleAlert, X } from 'lucide-react';
import { ApiError } from './api';
import type { DailyReport, Rate } from './api';

// ───────── 文案字典 ─────────
export const STATUS_TEXT: Record<string, string> = {
  draft: '草稿',
  submitted: '已提交待审',
  returned: '退回待改',
  approved: '审核通过',
  missing: '缺报',
};
export const ACTION_TEXT: Record<string, string> = {
  submit: '提交',
  resubmit: '修订重提',
  approve: '审核通过',
  return: '退回',
  publish: '签发',
};
export const ROLE_TEXT: Record<string, string> = { filler: '填报员', supervisor: '生产主管', manager: '管理人员' };
export const OBJECT_TEXT: Record<string, string> = { daily: '日报', weekly: '周报', monthly: '月报' };
export const FIELD_TEXT: Record<string, string> = {
  date: '业务日期',
  planned_qty: '计划量',
  completed_qty: '完工量',
  inspected_qty: '检验量',
  qualified_qty: '合格量',
  note: '备注',
  reason: '退回理由',
};
export const MODE_TEXT: Record<string, string> = { live: '真实模型', mock: '模拟模式', fallback: '规则模式', rule: '系统规则' };
export const OUTCOME_TEXT: Record<string, string> = {
  answered: '已回答',
  need_slot: '待补充',
  need_confirm: '待确认',
  executed: '已办理',
  cancelled: '已取消',
  denied: '已拦截：无权限',
  blocked: '已拦截：可疑指令',
  insufficient: '依据不足',
};
export const SOURCE_TEXT: Record<string, string> = { mes_import: '首次导入', chat: '对话补报', form: '表单填报' };
export const RESULT_TEXT: Record<string, string> = {
  success: '成功',
  denied: '已拒绝',
  invalid_state: '状态不符',
  duplicate: '重复操作',
  blocked: '已拦截',
  failed: '失败',
};

export function scopeText(scope?: string | null): string {
  if (scope === 'A') return 'A 线';
  if (scope === 'B') return 'B 线';
  if (scope === 'ALL') return '两线合计';
  return scope ?? '—';
}
export function typeText(type?: string | null): string {
  return type === 'weekly' ? '周报' : type === 'monthly' ? '月报' : (type ?? '—');
}

// ───────── 格式化 ─────────
/** 把带 +08:00 的时间戳显示为「YYYY-MM-DD HH:mm:ss」（按北京时间，不受浏览器时区影响） */
export function fmtTime(iso?: string | null): string {
  if (!iso) return '—';
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const d = new Date(t + 8 * 3600 * 1000);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`;
}
export function fmtNum(n?: number | null): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return n.toLocaleString('zh-CN');
}
export function rateText(r?: Rate | null): string {
  return r?.text ?? '—';
}
export function fmtBytes(n?: number | null): string {
  if (n === null || n === undefined) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
}
export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ');
}

// ───────── 数据请求 ─────────
export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}
export function toApiError(e: unknown): ApiError {
  if (e instanceof ApiError) return e;
  return new ApiError({ code: 'CLIENT_ERROR', message: '页面处理这一步时出了问题。', next_step: '请点「重试」；如仍不行，刷新页面后再试。' }, 0);
}
/** 进入页面即取数；依赖变化自动重取；reload() 手动重取 */
export function useAsync<T>(fn: () => Promise<T>, deps: DependencyList): AsyncState<T> {
  const [state, setState] = useState<{ data: T | null; error: ApiError | null; loading: boolean }>({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fnRef.current().then(
      (data) => alive && setState({ data, error: null, loading: false }),
      (e) => alive && setState({ data: null, error: toApiError(e), loading: false }),
    );
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

// ───────── 按钮 ─────────
type BtnVariant = 'primary' | 'default' | 'danger' | 'ghost';
interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: BtnVariant;
  size?: 'md' | 'sm';
  icon?: ReactNode;
  loading?: boolean;
}
const BTN: Record<BtnVariant, string> = { primary: 'btn-primary', default: 'btn-default', danger: 'btn-danger', ghost: 'btn-ghost' };
export function Button({ variant = 'default', size = 'md', icon, loading, children, className, disabled, type, ...rest }: ButtonProps) {
  return (
    <button
      type={type ?? 'button'}
      disabled={disabled || loading}
      className={cx(
        'btn inline-flex shrink-0 items-center justify-center gap-2 rounded-control border font-normal whitespace-nowrap',
        'disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer',
        size === 'sm' ? 'h-7 px-3 text-caption' : 'h-8 px-4 text-body',
        BTN[variant],
        className,
      )}
      {...rest}
    >
      {loading ? <Loader2 size={16} className="animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

// ───────── 布局 ─────────
export function PageHeader({ title, desc, actions }: { title: string; desc?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="m-0 text-page-title font-semibold text-ink">{title}</h1>
        {desc ? <p className="m-0 mt-1 text-body text-ink-2">{desc}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function Card({
  title,
  desc,
  actions,
  children,
  className,
  pad = 16,
}: {
  title?: ReactNode;
  desc?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
  pad?: 0 | 16 | 24;
}) {
  return (
    <section className={cx('mat-glass min-w-0 rounded-card', className)}>
      {title || actions ? (
        <header className={cx('flex flex-wrap items-center justify-between gap-2 px-4 py-3', children ? 'border-b border-ink/[0.06]' : null)}>
          <div className="min-w-0">
            <h2 className="m-0 text-card-title font-semibold text-ink">{title}</h2>
            {desc ? <p className="m-0 mt-1 text-caption text-ink-2">{desc}</p> : null}
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </header>
      ) : null}
      {children ? <div className={pad === 24 ? 'p-6' : pad === 16 ? 'p-4' : ''}>{children}</div> : null}
    </section>
  );
}

// ───────── 徽标 ─────────
export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
const TONE: Record<Tone, string> = {
  neutral: 'bg-neutral-soft text-ink-2 border-line',
  info: 'bg-info-soft text-info border-info/30',
  success: 'bg-success-soft text-success border-success/30',
  warning: 'bg-warning-soft text-warning border-warning/40',
  danger: 'bg-danger-soft text-danger border-danger/30',
};
export function Badge({ tone = 'neutral', children, title, strong }: { tone?: Tone; children: ReactNode; title?: string; strong?: boolean }) {
  return (
    <span
      title={title}
      className={cx(
        'inline-flex items-center gap-1 rounded-full border px-2 text-caption whitespace-nowrap',
        strong ? 'h-6 font-semibold' : 'h-5',
        TONE[tone],
      )}
    >
      {children}
    </span>
  );
}
const STATUS_TONE: Record<string, Tone> = { draft: 'neutral', submitted: 'info', returned: 'warning', approved: 'success', missing: 'danger' };
/** 日报状态徽标：草稿灰 / 待审蓝 / 退回橙 / 通过绿 / 缺报红 */
export function StatusBadge({ status, text }: { status: string; text?: string }) {
  return <Badge tone={STATUS_TONE[status] ?? 'neutral'}>{text ?? STATUS_TEXT[status] ?? status}</Badge>;
}
/** 「部分数据」醒目徽标 */
export function PartialBadge({ label }: { label?: string }) {
  return (
    <Badge tone="warning" strong title="本期还有日报未报或未通过审核，汇总只含已通过的部分">
      <TriangleAlert size={12} aria-hidden />
      {label ?? '部分数据'}
    </Badge>
  );
}
const MODE_TONE: Record<string, Tone> = { live: 'success', mock: 'info', fallback: 'warning', rule: 'neutral' };
/** 模式徽标：真实模型 / 模拟模式 / 规则模式 */
export function ModeBadge({ mode }: { mode?: string | null }) {
  if (!mode) return null;
  return <Badge tone={MODE_TONE[mode] ?? 'neutral'}>{MODE_TEXT[mode] ?? mode}</Badge>;
}

// ───────── 三态：加载 / 空 / 报错 ─────────
export function Loading({ text = '正在读取数据，请稍等…' }: { text?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 px-4 py-8 text-body text-ink-2">
      <Loader2 size={16} className="animate-spin text-accent" aria-hidden />
      {text}
    </div>
  );
}
export function Empty({ title, hint, action }: { title: string; hint?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
      <Inbox size={24} className="text-ink-3" aria-hidden />
      <div className="text-body font-semibold text-ink">{title}</div>
      {hint ? <div className="max-w-md text-caption text-ink-2">{hint}</div> : null}
      {action}
    </div>
  );
}
/** 报错：直接展示信封里的 message 与 next_step，不显示原始数据 */
export function ErrorState({ error, onRetry, compact }: { error: ApiError | null; onRetry?: () => void; compact?: boolean }) {
  if (!error) return null;
  return (
    <div role="alert" className={cx('rounded-card border border-danger/30 bg-danger-soft text-ink', compact ? 'p-3' : 'p-4')}>
      <div className="flex items-start gap-2">
        <AlertCircle size={16} className="mt-0.5 shrink-0 text-danger" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="text-body font-semibold break-words">{error.message}</div>
          {error.nextStep ? <div className="mt-1 text-body text-ink-2 break-words">下一步：{error.nextStep}</div> : null}
          {onRetry ? (
            <div className="mt-2">
              <Button size="sm" icon={<RefreshCw size={12} aria-hidden />} onClick={onRetry}>
                重试
              </Button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
/** 行内提示条 */
export function Notice({ tone = 'info', title, children }: { tone?: Tone; title?: ReactNode; children?: ReactNode }) {
  const Icon = tone === 'success' ? CheckCircle2 : tone === 'warning' || tone === 'danger' ? TriangleAlert : Info;
  return (
    <div className={cx('flex items-start gap-2 rounded-control border px-3 py-2 text-body', TONE[tone])}>
      <Icon size={16} className="mt-0.5 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 text-ink break-words">
        {title ? <div className="font-semibold">{title}</div> : null}
        {children}
      </div>
    </div>
  );
}

// ───────── 弹窗 ─────────
export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  width = 520,
}: {
  open: boolean;
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-[rgba(18,28,44,.32)] animate-scrim" onMouseDown={onClose} aria-hidden />
      <div
        role="dialog"
        aria-modal="true"
        className="mat-frost-pop relative flex max-h-full w-full flex-col rounded-card animate-fade-in"
        style={{ maxWidth: width }}
      >
        <div className="flex items-center justify-between gap-2 border-b border-ink/[0.06] px-6 py-4">
          <h2 className="m-0 min-w-0 text-card-title font-semibold break-words">{title}</h2>
          <button type="button" aria-label="关闭" onClick={onClose} className="press flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-control border-0 bg-transparent text-ink-2 hover:bg-ink/[0.06]">
            <X size={16} aria-hidden />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">{children}</div>
        {footer ? <div className="flex flex-wrap justify-end gap-2 rounded-b-card border-t border-ink/[0.06] px-6 py-4">{footer}</div> : null}
      </div>
    </div>
  );
}

/** 高危操作二次确认弹窗：正文放预览，底部「确认 / 再想想」 */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmText = '确认',
  cancelText = '再想想',
  danger,
  busy,
  error,
  confirmDisabled,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: ReactNode;
  children: ReactNode;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
  busy?: boolean;
  error?: ApiError | null;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Modal
      open={open}
      title={title}
      onClose={busy ? () => undefined : onCancel}
      footer={
        <>
          <Button onClick={onCancel} disabled={busy}>
            {cancelText}
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} loading={busy} disabled={confirmDisabled} onClick={onConfirm}>
            {confirmText}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {children}
        {error ? <ErrorState error={error} compact /> : null}
      </div>
    </Modal>
  );
}

// ───────── 表单 ─────────
export const inputCls =
  'field h-8 w-full min-w-0 rounded-control border border-line-strong bg-surface px-3 text-body text-ink placeholder:text-ink-3 hover:border-ink-3 disabled:bg-surface-alt disabled:text-ink-3';
export function Field({ label, hint, error, children, required }: { label: string; hint?: ReactNode; error?: ReactNode; children: ReactNode; required?: boolean }) {
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="text-caption text-ink-2">
        {label}
        {required ? <span className="text-danger"> *</span> : null}
      </span>
      {children}
      {error ? <span className="text-caption text-danger">{error}</span> : hint ? <span className="text-caption text-ink-3">{hint}</span> : null}
    </label>
  );
}

/** 分段选择：几个互斥选项里选一个。底槽是一条淡色凹槽，选中的那格是一小块白底 */
export function Seg<T extends string>({ value, options, onChange, label }: { value: T; options: Array<[T, string]>; onChange: (v: T) => void; label?: string }) {
  return (
    <div className="inline-flex flex-wrap gap-0.5 rounded-control bg-ink/[0.06] p-0.5" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={value === v}
          onClick={() => onChange(v)}
          className={cx(
            'press h-7 cursor-pointer rounded-[6px] border-0 px-3 text-body whitespace-nowrap',
            value === v ? 'seg-on font-semibold text-ink' : 'bg-transparent text-ink-2 hover:text-ink',
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

// ───────── 数据展示 ─────────
export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone }) {
  const color = tone === 'danger' ? 'text-danger' : tone === 'warning' ? 'text-warning' : tone === 'success' ? 'text-success' : 'text-ink';
  return (
    <div className="min-w-0 rounded-control border border-ink/[0.07] bg-surface px-3 py-2">
      <div className="text-caption text-ink-2">{label}</div>
      <div className={cx('text-page-title font-semibold tabular-nums break-words', color)}>{value}</div>
      {sub ? <div className="text-caption text-ink-3">{sub}</div> : null}
    </div>
  );
}

/** 表格外壳：表格过宽时只在卡片内部横向滚动，页面本身不溢出 */
export function TableWrap({ children }: { children: ReactNode }) {
  return (
    <div className="w-full max-w-full overflow-x-auto">
      <table className="w-full border-collapse text-left text-body [&_td]:border-t [&_td]:border-line [&_td]:px-3 [&_td]:py-2 [&_td]:align-top [&_th]:bg-ink/[0.03] [&_th]:px-3 [&_th]:py-2 [&_th]:text-caption [&_th]:font-semibold [&_th]:text-ink-2 [&_th]:whitespace-nowrap">
        {children}
      </table>
    </div>
  );
}

/** 键值清单（两列对齐，窄屏自动换行） */
export function KV({ items }: { items: Array<[string, ReactNode]> }) {
  return (
    <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-body">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-2 whitespace-nowrap">{k}</dt>
          <dd className="m-0 min-w-0 break-words text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** 简易翻页 */
export function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink/[0.06] px-4 py-3 text-caption text-ink-2">
      <span>
        共 {total} 条，第 {page} / {pages} 页
      </span>
      <span className="flex gap-2">
        <Button size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          上一页
        </Button>
        <Button size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          下一页
        </Button>
      </span>
    </div>
  );
}

/** 日报预览卡：编号、日期、四项数量、两项比率；用于确认弹窗与对话草稿预览 */
export function DailyCard({ report, title }: { report: Partial<DailyReport>; title?: string }) {
  const cell = (label: string, v: number | null | undefined) => (
    <div className="min-w-0 rounded-control border border-line bg-surface px-2 py-1">
      <div className="text-caption text-ink-2">{label}</div>
      <div className="text-card-title font-semibold tabular-nums">{v === null || v === undefined ? <span className="text-danger">未填</span> : `${fmtNum(v)} 件`}</div>
    </div>
  );
  return (
    <div className="rounded-card border border-line bg-surface-alt p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-body font-semibold">{title ?? '日报预览'}</span>
        {report.report_id ? <span className="font-mono text-caption text-ink-2">{report.report_id}</span> : null}
        {report.status ? <StatusBadge status={report.status} text={report.status_text} /> : null}
      </div>
      <div className="mb-2 text-caption text-ink-2">
        {report.line_id ? `${report.line_id} 线 · ` : ''}
        {report.date ?? ''}
        {report.revision && report.revision > 1 ? ` · 第 ${report.revision} 次提交` : ''}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {cell('计划量', report.planned_qty)}
        {cell('完工量', report.completed_qty)}
        {cell('检验量', report.inspected_qty)}
        {cell('合格量', report.qualified_qty)}
      </div>
      {report.plan_completion_rate || report.inspection_pass_rate ? (
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-caption text-ink-2">
          <span>计划完成率 {rateText(report.plan_completion_rate)}</span>
          <span>检验合格率 {rateText(report.inspection_pass_rate)}</span>
        </div>
      ) : null}
      {report.note ? <div className="mt-2 text-caption text-ink-2 break-words">备注：{report.note}</div> : null}
      {report.return_reason ? <div className="mt-2 text-caption text-warning break-words">退回意见：{report.return_reason}</div> : null}
    </div>
  );
}
