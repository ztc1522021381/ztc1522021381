// 日报写操作的二次确认流程：提交 / 修订重提 / 审核通过 / 退回（契约第 3 章二次确认协议、第 6 章接口 13–16）。
import { useCallback, useEffect, useState } from 'react';
import { api, unwrap } from '../../api';
import type { ApiError, ConfirmPreview, DailyActionDone, DailyReport } from '../../api';
import { Button, ConfirmDialog, DailyCard, ErrorState, Field, Loading, Modal, Notice, cx, toApiError } from '../../ui';

export type DailyAction = 'submit' | 'resubmit' | 'approve' | 'return';

const META: Record<DailyAction, { title: string; note: string; confirm: string; danger?: boolean }> = {
  submit: { title: '确认提交日报', note: '提交后将交给生产主管审核，提交后不能再改，除非被退回。', confirm: '确认提交' },
  resubmit: { title: '确认修订重提', note: '重提后将再次交给生产主管审核，审核前不能再改，除非再次被退回。', confirm: '确认重提' },
  approve: { title: '确认审核通过', note: '通过后这份日报将锁定，并计入周报月报。', confirm: '确认通过' },
  return: { title: '确认退回日报', note: '退回后填报员需修改重提。', confirm: '确认退回', danger: true },
};

/** 这些错误说明令牌或预览已失效，需要重新预览 */
const RETRY_CODES = new Set(['CONFIRM_TOKEN_INVALID', 'PREVIEW_STALE', 'CONFIRM_REQUIRED']);
/** 这些错误说明日报状态已变，需要刷新列表 */
const STALE_CODES = new Set(['INVALID_STATE', 'DUPLICATE_ACTION']);

export function ActionFlow({
  report,
  action,
  onClose,
  onDone,
  onStale,
}: {
  report: DailyReport;
  action: DailyAction;
  onClose: () => void;
  onDone: (res: DailyActionDone) => void;
  onStale: () => void;
}) {
  const meta = META[action];
  const isReturn = action === 'return';
  const [phase, setPhase] = useState<'reason' | 'preview'>(isReturn ? 'reason' : 'preview');
  const [reason, setReason] = useState('');
  const [sentReason, setSentReason] = useState('');
  const [preview, setPreview] = useState<Partial<DailyReport> | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [blocked, setBlocked] = useState(false);

  const fail = useCallback(
    (e: unknown) => {
      const err = toApiError(e);
      setError(err);
      if (RETRY_CODES.has(err.code)) setToken(null);
      if (STALE_CODES.has(err.code)) {
        setBlocked(true);
        onStale();
      }
    },
    [onStale],
  );

  const loadPreview = useCallback(async () => {
    setBusy(true);
    setError(null);
    setToken(null);
    const r = reason.trim();
    try {
      const res = await api.dailyAction<ConfirmPreview>(report.report_id, action, isReturn ? { confirm: false, reason: r } : { confirm: false });
      const raw = (res?.preview ?? res) as unknown;
      const pv = unwrap<Partial<DailyReport>>(raw, 'report');
      setPreview(pv && typeof pv === 'object' ? pv : report);
      setToken(res?.confirm_token ?? null);
      setSentReason(r);
      setPhase('preview');
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }, [action, fail, isReturn, reason, report]);

  useEffect(() => {
    if (!isReturn) void loadPreview();
    // 只在打开时取一次预览
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const doConfirm = async () => {
    if (!token) {
      void loadPreview();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.dailyAction<DailyActionDone>(
        report.report_id,
        action,
        isReturn ? { confirm: true, confirm_token: token, reason: sentReason } : { confirm: true, confirm_token: token },
      );
      onDone(res ?? ({} as DailyActionDone));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const len = reason.trim().length;
  const reasonOk = len >= 2 && len <= 200;

  if (phase === 'reason') {
    return (
      <Modal
        open
        title={`退回日报 ${report.report_id}`}
        onClose={busy ? () => undefined : onClose}
        width={560}
        footer={
          <>
            <Button onClick={onClose} disabled={busy}>
              取消
            </Button>
            <Button variant="primary" loading={busy} disabled={!reasonOk} onClick={() => void loadPreview()}>
              下一步：预览
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <DailyCard report={report} title="要退回的日报" />
          <Field
            label="退回理由"
            required
            error={len > 0 && !reasonOk ? (len < 2 ? '理由至少写 2 个字' : '理由最多 200 字') : undefined}
            hint="写清楚哪里不对、要怎么改，填报员会看到这段话。"
          >
            <textarea
              className={cx('min-h-24 w-full min-w-0 field rounded-control border border-line-strong bg-surface p-2 text-body text-ink placeholder:text-ink-3')}
              value={reason}
              maxLength={200}
              placeholder="例如：检验量填成了完工量，请按质检记录更正后重提"
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
          <div className={cx('text-right text-caption', reasonOk || len === 0 ? 'text-ink-3' : 'text-danger')}>{len} / 200 字</div>
          {error ? <ErrorState error={error} compact /> : null}
        </div>
      </Modal>
    );
  }

  const needRetry = !token && !busy;
  return (
    <ConfirmDialog
      open
      title={meta.title}
      confirmText={needRetry ? '重新预览' : meta.confirm}
      cancelText={isReturn ? '上一步' : '再想想'}
      danger={meta.danger && !needRetry}
      busy={busy}
      error={error}
      confirmDisabled={blocked}
      onConfirm={() => void doConfirm()}
      onCancel={() => {
        if (busy) return;
        if (isReturn) {
          setPhase('reason');
          setError(null);
          setBlocked(false);
        } else onClose();
      }}
    >
      {busy && !preview ? (
        <Loading text="正在生成预览…" />
      ) : preview ? (
        <>
          <DailyCard report={preview} title="确认前预览" />
          {isReturn ? (
            <div className="rounded-control border border-warning/40 bg-warning-soft px-3 py-2 text-body break-words">
              <span className="text-ink-2">退回理由：</span>
              {sentReason}
            </div>
          ) : null}
          <Notice tone={meta.danger ? 'warning' : 'info'}>{meta.note}</Notice>
        </>
      ) : null}
      {needRetry && error && RETRY_CODES.has(error.code) ? (
        <Notice tone="warning">预览已失效（可能超时或数据有变化），请点「重新预览」再确认一次。</Notice>
      ) : null}
      {blocked ? <Notice tone="warning">这份日报的状态已经变了，列表已自动刷新。请关闭弹窗后按最新状态操作。</Notice> : null}
    </ConfirmDialog>
  );
}
