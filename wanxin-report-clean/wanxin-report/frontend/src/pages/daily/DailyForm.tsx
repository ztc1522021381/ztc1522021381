// 填报员的日报表单：保存草稿（接口 11）/ 修改草稿或退回件（接口 12），可提交时转入二次确认。
import { useState } from 'react';
import { api } from '../../api';
import type { ApiError, DailyInput, DailyReport, DraftResult, FieldViolation } from '../../api';
import { Button, ErrorState, FIELD_TEXT, Field, Modal, Notice, cx, inputCls, toApiError } from '../../ui';
import { DATA_START, CUTOFF } from './dates';

type QtyKey = 'planned_qty' | 'completed_qty' | 'inspected_qty' | 'qualified_qty';
const QTY_KEYS: QtyKey[] = ['planned_qty', 'completed_qty', 'inspected_qty', 'qualified_qty'];

function toText(v: number | null | undefined): string {
  return v === null || v === undefined ? '' : String(v);
}

export function DailyForm({
  report,
  initialDate,
  onClose,
  onSaved,
  onSubmit,
}: {
  /** 修改已有记录时传入；新建时为空 */
  report: DailyReport | null;
  initialDate?: string;
  onClose: () => void;
  onSaved: () => void;
  onSubmit: (report: DailyReport, action: 'submit' | 'resubmit') => void;
}) {
  const [current, setCurrent] = useState<DailyReport | null>(report);
  const [date, setDate] = useState(report?.date ?? initialDate ?? '');
  const [qty, setQty] = useState<Record<QtyKey, string>>({
    planned_qty: toText(report?.planned_qty),
    completed_qty: toText(report?.completed_qty),
    inspected_qty: toText(report?.inspected_qty),
    qualified_qty: toText(report?.qualified_qty),
  });
  const [note, setNote] = useState(report?.note ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [fieldErr, setFieldErr] = useState<Record<string, string>>({});
  const [result, setResult] = useState<DraftResult | null>(null);
  const [canSubmit, setCanSubmit] = useState(false);

  const returned = current?.status === 'returned';
  const editing = !!current;

  const touch = () => setCanSubmit(false);

  const save = async () => {
    const local: Record<string, string> = {};
    const nums: Partial<Record<QtyKey, number | null>> = {};
    for (const k of QTY_KEYS) {
      const t = qty[k].trim();
      if (t === '') nums[k] = null;
      else if (!/^\d+$/.test(t)) local[k] = '请填不小于 0 的整数';
      else nums[k] = Number(t);
    }
    if (!editing && !date) local.date = '请选择业务日期';
    if (note.length > 200) local.note = '备注最多 200 字';
    setFieldErr(local);
    if (Object.keys(local).length) return;

    const body: DailyInput = {
      planned_qty: nums.planned_qty ?? null,
      completed_qty: nums.completed_qty ?? null,
      inspected_qty: nums.inspected_qty ?? null,
      qualified_qty: nums.qualified_qty ?? null,
      note,
    };
    setBusy(true);
    setError(null);
    try {
      const res = current ? await api.dailyUpdate(current.report_id, body) : await api.dailyDraft({ ...body, date });
      setResult(res ?? null);
      if (res?.report) setCurrent(res.report);
      setCanSubmit(!!res?.can_submit);
      onSaved();
    } catch (e) {
      const err = toApiError(e);
      setError(err);
      if (err.code === 'VALIDATION_ERROR') {
        const fields = (err.details?.fields ?? []) as FieldViolation[];
        const map: Record<string, string> = {};
        if (Array.isArray(fields)) for (const f of fields) if (f?.field) map[f.field] = f.message;
        setFieldErr(map);
      }
    } finally {
      setBusy(false);
    }
  };

  const missing = result?.missing_fields ?? [];
  const violations = result?.violations ?? [];
  const violationOf = (k: string) => violations.find((v) => v.field === k)?.message;

  const title = returned ? `修改并重提 ${current?.report_id ?? ''}` : editing ? `继续填写 ${current?.report_id ?? ''}` : '填一份日报';

  return (
    <Modal
      open
      title={title}
      onClose={busy ? () => undefined : onClose}
      width={600}
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            关闭
          </Button>
          <Button variant={canSubmit ? 'default' : 'primary'} loading={busy} onClick={() => void save()}>
            保存草稿
          </Button>
          {canSubmit && current ? (
            <Button variant="primary" disabled={busy} onClick={() => onSubmit(current, returned ? 'resubmit' : 'submit')}>
              {returned ? '修订重提' : '提交'}
            </Button>
          ) : null}
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Notice tone="info">填写规则：合格量 ≤ 检验量 ≤ 完工量；完工量可以超过计划量。五项都填齐、检查无误后才能提交。</Notice>
        {returned && current?.return_reason ? (
          <Notice tone="warning" title="主管的退回意见">
            {current.return_reason}
          </Notice>
        ) : null}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={FIELD_TEXT.date} required error={fieldErr.date ?? violationOf('date')} hint={editing ? '已有记录的日期不能改' : '只能选本线的应报日'}>
            <input
              type="date"
              className={inputCls}
              value={date}
              min={DATA_START}
              max={CUTOFF}
              disabled={editing}
              onChange={(e) => {
                setDate(e.target.value);
                touch();
              }}
            />
          </Field>
          {QTY_KEYS.map((k) => (
            <Field key={k} label={`${FIELD_TEXT[k]}（件）`} required error={fieldErr[k] ?? violationOf(k)}>
              <input
                type="number"
                inputMode="numeric"
                min={0}
                step={1}
                className={inputCls}
                value={qty[k]}
                placeholder="未填"
                onChange={(e) => {
                  setQty((q) => ({ ...q, [k]: e.target.value }));
                  touch();
                }}
              />
            </Field>
          ))}
        </div>
        <Field label={FIELD_TEXT.note} error={fieldErr.note ?? violationOf('note')} hint={`选填，${note.length} / 200 字`}>
          <textarea
            className={cx('min-h-16 w-full min-w-0 field rounded-control border border-line-strong bg-surface p-2 text-body text-ink placeholder:text-ink-3')}
            value={note}
            maxLength={200}
            placeholder="例如：下午换模停机 1 小时"
            onChange={(e) => {
              setNote(e.target.value);
              touch();
            }}
          />
        </Field>
        {result ? (
          missing.length || violations.length ? (
            <Notice tone="warning" title="草稿已保存，但还不能提交">
              {missing.length ? <div>还差：{missing.map((f) => FIELD_TEXT[f] ?? f).join('、')}</div> : null}
              {violations.map((v, i) => (
                <div key={`${v.field}-${i}`}>· {v.message}</div>
              ))}
            </Notice>
          ) : canSubmit ? (
            <Notice tone="success" title="草稿已保存，检查通过">
              点右下角「{returned ? '修订重提' : '提交'}」，确认预览后交给主管审核。
            </Notice>
          ) : (
            <Notice tone="info">草稿已保存。修改内容后请再点一次「保存草稿」。</Notice>
          )
        ) : null}
        {error ? <ErrorState error={error} compact /> : null}
      </div>
    </Modal>
  );
}
