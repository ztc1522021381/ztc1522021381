// 执行轨迹时间线：固定 7 步（状态色、耗时、摘要、引用可点开）。
import { useState } from 'react';
import { Ban, Check, ChevronDown, ChevronRight, CircleSlash, Flag, Minus, ShieldAlert, TriangleAlert } from 'lucide-react';
import type { Trace, TraceStep } from '../api';
import { Badge, ModeBadge, OUTCOME_TEXT, cx, fmtTime } from '../ui';
import type { Tone } from '../ui';

const STEP_NAMES: Array<[string, string]> = [
  ['auth', '核对登录身份'],
  ['injection_check', '检查可疑指令'],
  ['intent_route', '弄清要办什么'],
  ['tool_exec', '系统计算或查制度'],
  ['permission_filter', '按权限筛选'],
  ['generate', '组织回答'],
  ['audit', '记入审计'],
];

const STEP_STATUS: Record<string, { text: string; tone: Tone; dot: string }> = {
  ok: { text: '通过', tone: 'success', dot: 'bg-success text-white' },
  flagged: { text: '已标记', tone: 'warning', dot: 'bg-warning text-white' },
  blocked: { text: '已拦截', tone: 'danger', dot: 'bg-danger text-white' },
  denied: { text: '已拒绝', tone: 'danger', dot: 'bg-danger text-white' },
  skipped: { text: '已跳过', tone: 'neutral', dot: 'bg-neutral-soft text-ink-3' },
  fallback: { text: '改用规则', tone: 'warning', dot: 'bg-warning text-white' },
  error: { text: '出错', tone: 'danger', dot: 'bg-danger text-white' },
};

function StepIcon({ status }: { status: string }) {
  const p = { size: 12, 'aria-hidden': true } as const;
  if (status === 'ok') return <Check {...p} />;
  if (status === 'flagged') return <Flag {...p} />;
  if (status === 'blocked') return <ShieldAlert {...p} />;
  if (status === 'denied') return <Ban {...p} />;
  if (status === 'skipped') return <Minus {...p} />;
  if (status === 'fallback') return <TriangleAlert {...p} />;
  return <CircleSlash {...p} />;
}

/** 按固定 7 步补齐：后端没返回的步骤显示为「未返回」 */
export function normalizeSteps(steps: TraceStep[] | undefined): TraceStep[] {
  const byKey = new Map((steps ?? []).map((s) => [s.key, s]));
  const bySeq = new Map((steps ?? []).map((s) => [s.seq, s]));
  return STEP_NAMES.map(([key, name], i) => {
    const hit = byKey.get(key) ?? bySeq.get(i + 1);
    return hit ? { ...hit, seq: i + 1, name } : { seq: i + 1, key, name, status: 'skipped', summary: '本次未返回这一步的记录', refs: [] };
  });
}

function Step({ step, last }: { step: TraceStep; last: boolean }) {
  const [open, setOpen] = useState(false);
  const meta = STEP_STATUS[step.status] ?? { text: step.status, tone: 'neutral' as Tone, dot: 'bg-neutral-soft text-ink-3' };
  const refs = step.refs ?? [];
  return (
    <li className="relative flex gap-3 pb-3 last:pb-0">
      {!last ? <span className="absolute top-6 bottom-0 left-[11px] w-px bg-line" aria-hidden /> : null}
      <span className={cx('z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full', meta.dot)}>
        <StepIcon status={step.status} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-body font-semibold text-ink">
            {step.seq}. {step.name}
          </span>
          <Badge tone={meta.tone}>{meta.text}</Badge>
          {step.mode ? <ModeBadge mode={step.mode} /> : null}
          {typeof step.duration_ms === 'number' ? <span className="text-caption text-ink-3">{step.duration_ms} 毫秒</span> : null}
        </div>
        {step.summary ? <div className="mt-1 text-body text-ink-2 break-words">{step.summary}</div> : null}
        {refs.length > 0 ? (
          <div className="mt-1">
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              className="inline-flex cursor-pointer items-center gap-1 rounded-control border-0 bg-transparent p-0 text-caption text-accent hover:underline"
              aria-expanded={open}
            >
              {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
              引用 {refs.length} 项
            </button>
            {open ? (
              <ul className="m-0 mt-1 flex list-none flex-wrap gap-1 p-0">
                {refs.map((r) => (
                  <li key={`${r.type}:${r.id}`}>
                    <Badge tone={r.type === 'kb' ? 'info' : 'neutral'} title={r.id}>
                      {r.label || r.id}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </li>
  );
}

/** 轨迹时间线正文（始终展开） */
export function TraceTimeline({ trace }: { trace: Trace }) {
  const steps = normalizeSteps(trace.steps);
  return (
    <div className="min-w-0">
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-caption text-ink-2">
        <span className="font-mono">{trace.trace_id}</span>
        {trace.outcome ? <span>结果：{OUTCOME_TEXT[trace.outcome] ?? trace.outcome}</span> : null}
        {trace.mode ? <ModeBadge mode={trace.mode} /> : null}
        {typeof trace.duration_ms === 'number' ? <span>总耗时 {trace.duration_ms} 毫秒</span> : null}
        {typeof trace.llm_calls === 'number' ? <span>模型调用 {trace.llm_calls} 次</span> : null}
        {trace.started_at ? <span>{fmtTime(trace.started_at)}</span> : null}
      </div>
      <ol className="m-0 list-none p-0">
        {steps.map((s, i) => (
          <Step key={s.key} step={s} last={i === steps.length - 1} />
        ))}
      </ol>
    </div>
  );
}

/** 可展开的轨迹：默认收起，标题行显示「执行轨迹（7 步）」 */
export function TraceFold({ trace, defaultOpen = false }: { trace?: Trace | null; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  if (!trace) return null;
  const steps = normalizeSteps(trace.steps);
  const stopped = steps.find((s) => s.status === 'blocked' || s.status === 'denied' || s.status === 'error');
  return (
    <div className="rounded-control border border-line bg-surface">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full cursor-pointer flex-wrap items-center gap-2 rounded-control border-0 bg-transparent px-3 py-2 text-left text-caption text-ink-2 hover:bg-surface-alt"
      >
        {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
        <span className="font-semibold text-ink">执行轨迹（7 步）</span>
        <span className="flex items-center gap-1" aria-hidden>
          {steps.map((s) => (
            <span key={s.key} className={cx('h-2 w-2 rounded-full', (STEP_STATUS[s.status] ?? STEP_STATUS.skipped).dot)} />
          ))}
        </span>
        {stopped ? (
          <span className="text-danger">
            第 {stopped.seq} 步{STEP_STATUS[stopped.status]?.text}
          </span>
        ) : (
          <span>点开查看每一步做了什么</span>
        )}
      </button>
      {open ? (
        <div className="border-t border-line px-3 py-3">
          <TraceTimeline trace={trace} />
        </div>
      ) : null}
    </div>
  );
}
