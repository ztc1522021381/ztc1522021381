// 备份与恢复（接口 32 列表、33 立即备份、34 恢复）。恢复强制二次确认。
import { useState } from 'react';
import { DatabaseBackup, History } from 'lucide-react';
import { api, itemsOf } from '../api';
import type { ApiError, BackupItem, BackupRetention } from '../api';
import { useApp } from '../app-context';
import { ExportButton } from '../components/ExportButton';
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Empty,
  ErrorState,
  Field,
  KV,
  Loading,
  Notice,
  PageHeader,
  TableWrap,
  cx,
  fmtBytes,
  fmtTime,
  inputCls,
  toApiError,
  useAsync,
} from '../ui';

const KIND_TEXT: Record<string, string> = {
  initial: '首次导入后',
  startup: '启动时',
  scheduled: '定时',
  manual: '手动',
  pre_restore: '恢复前自动另存',
};

function Sha({ value }: { value?: string | null }) {
  if (!value) return <span className="text-ink-3">—</span>;
  return (
    <span className="font-mono text-caption whitespace-nowrap" title={value}>
      {value.slice(0, 12)}…
    </span>
  );
}

export default function Backups() {
  const { toast, endSession } = useApp();
  const st = useAsync(() => api.backups().then((d) => itemsOf<BackupItem>(d)), []);
  const keep = useAsync<BackupRetention>(() => api.backupRetention(), []);
  const [keepSaving, setKeepSaving] = useState(false);
  const [keepError, setKeepError] = useState<ApiError | null>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<ApiError | null>(null);
  const [target, setTarget] = useState<BackupItem | null>(null);
  const [typed, setTyped] = useState('');
  const [restoring, setRestoring] = useState(false);
  const [restoreError, setRestoreError] = useState<ApiError | null>(null);

  const list = [...(st.data ?? [])].sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0));

  const create = async () => {
    setCreating(true);
    setCreateError(null);
    try {
      await api.backupCreate();
      toast('已完成一次手动备份', 'success');
      st.reload();
    } catch (e) {
      setCreateError(toApiError(e));
    } finally {
      setCreating(false);
    }
  };

  const changeKeep = async (days: number) => {
    setKeepSaving(true);
    setKeepError(null);
    try {
      await api.setBackupRetention(days);
      toast(days === 0 ? '已改为一直保留' : `已改为保留 ${days} 天，下次备份时生效`, 'success');
      keep.reload();
    } catch (e) {
      setKeepError(toApiError(e));
    } finally {
      setKeepSaving(false);
    }
  };
  const totalBytes = (st.data ?? []).reduce((sum, b) => sum + (b.size_bytes || 0), 0);

  const openRestore = (b: BackupItem) => {
    setTarget(b);
    setTyped('');
    setRestoreError(null);
  };
  const closeRestore = () => {
    if (restoring) return;
    setTarget(null);
    setTyped('');
    setRestoreError(null);
  };

  const restore = async () => {
    if (!target) return;
    setRestoring(true);
    setRestoreError(null);
    try {
      await api.backupRestore(target.name);
      endSession(`数据已恢复到 ${fmtTime(target.created_at)} 的备份（${target.name}）。所有会话已失效，请重新选择身份。`);
    } catch (e) {
      setRestoreError(toApiError(e));
      setRestoring(false);
    }
  };

  const createBtn = (
    <Button variant="primary" icon={<DatabaseBackup size={16} aria-hidden />} loading={creating} onClick={create}>
      立即备份
    </Button>
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title="备份与恢复"
        desc="系统每次启动和每 30 分钟自动备份一次，也可以手动备份。恢复会用所选备份替换当前全部数据。"
        actions={createBtn}
      />
      {createError ? <ErrorState error={createError} compact /> : null}

      <Card title="保留多久" desc="默认一直保留，不自动删除。手动备份和首次导入后的备份任何时候都不会被清理。">
        <div className="flex flex-wrap items-end gap-4">
          <Field label="自动备份保留时长">
            <select
              className={cx(inputCls, 'w-56')}
              disabled={keepSaving || !keep.data}
              value={keep.data ? (keep.data.source === 'env' ? 'env' : String(keep.data.days)) : ''}
              onChange={(e) => {
                if (e.target.value !== 'env' && e.target.value !== '') void changeKeep(Number(e.target.value));
              }}
            >
              {!keep.data ? <option value="">正在读取…</option> : null}
              {keep.data?.source === 'env' ? <option value="env">按配置文件（保留最新 {keep.data.env_keep} 份）</option> : null}
              <option value="0">一直保留（默认）</option>
              <option value="30">保留 30 天</option>
              <option value="90">保留 90 天</option>
              <option value="180">保留 180 天</option>
              <option value="365">保留 1 年</option>
            </select>
          </Field>
          <div className="min-w-0 flex-1 pb-1 text-caption text-ink-2">
            {keep.data && keep.data.source !== 'env' && keep.data.days > 0
              ? `超过 ${keep.data.days} 天的自动备份，每天最新的一份移入归档目录长期保留，同一天其余的清理。`
              : keep.data?.source === 'env'
                ? '当前按配置文件里的 BACKUP_KEEP 保留；在这里选择后，以这里为准。'
                : '所有备份都留着。备份多了会占磁盘，可以按需要改成只保留一段时间。'}
            {st.data ? ` 现有 ${st.data.length} 份，共 ${fmtBytes(totalBytes)}` : ''}
            {keep.data && keep.data.archived > 0 ? `；归档目录里另有 ${keep.data.archived} 份。` : st.data ? '。' : ''}
          </div>
        </div>
        {keepError ? <div className="mt-3"><ErrorState error={keepError} compact /></div> : null}
        {keep.error ? <div className="mt-3"><ErrorState error={keep.error} onRetry={keep.reload} compact /></div> : null}
      </Card>

      <Card title="备份列表" desc="按时间从新到旧排列" pad={0}>
        {st.loading ? (
          <Loading />
        ) : st.error ? (
          <div className="p-4">
            <ErrorState error={st.error} onRetry={st.reload} />
          </div>
        ) : list.length === 0 ? (
          <Empty title="还没有备份" hint="点右上角「立即备份」，先存一份当前数据。" action={createBtn} />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th>备份时间</th>
                <th>文件名</th>
                <th>类型</th>
                <th>大小</th>
                <th>校验值</th>
                <th>校验状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {list.map((b) => (
                <tr key={b.name}>
                  <td className="whitespace-nowrap">{fmtTime(b.created_at)}</td>
                  <td className="min-w-40 font-mono text-caption break-all">{b.name}</td>
                  <td className="whitespace-nowrap">{KIND_TEXT[b.kind] ?? b.kind ?? '—'}</td>
                  <td className="whitespace-nowrap">{fmtBytes(b.size_bytes)}</td>
                  <td>
                    <Sha value={b.sha256} />
                  </td>
                  <td>
                    {b.verified === true ? (
                      <Badge tone="success">校验通过</Badge>
                    ) : b.verified === false ? (
                      <Badge tone="danger">校验未通过</Badge>
                    ) : (
                      <Badge>未校验</Badge>
                    )}
                    {b.encrypted ? <span className="ml-1"><Badge>已加密</Badge></span> : null}
                  </td>
                  <td>
                    <div className="flex flex-nowrap gap-2">
                      <ExportButton size="sm" label="下载" done="已下载，下载动作已记入审计" path={`/backups/${encodeURIComponent(b.name)}/download`} filename={b.name} />
                      <Button size="sm" icon={<History size={12} aria-hidden />} onClick={() => openRestore(b)}>
                        恢复到这一份
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>

      <ConfirmDialog
        open={!!target}
        title="确认恢复到这份备份？"
        danger
        busy={restoring}
        confirmText="确认恢复"
        confirmDisabled={typed.trim() !== '恢复'}
        error={null}
        onConfirm={restore}
        onCancel={closeRestore}
      >
        {target ? (
          <>
            <KV
              items={[
                ['备份文件名', <span className="font-mono text-caption break-all">{target.name}</span>],
                ['备份时间', fmtTime(target.created_at)],
                ['类型', KIND_TEXT[target.kind] ?? target.kind ?? '—'],
                ['校验值前 16 位', <span className="font-mono text-caption break-all">{(target.sha256 ?? '').slice(0, 16) || '—'}</span>],
              ]}
            />
            {target.verified === false ? <Notice tone="danger">这份备份校验未通过，恢复很可能会被系统拒绝。</Notice> : null}
            <Notice tone="warning" title="恢复后会发生什么">
              <ul className="m-0 mt-1 flex flex-col gap-1 pl-4">
                <li>恢复前系统会先自动另存一份当前数据（恢复前备份）。</li>
                <li>恢复后，日报回到备份当时的状态，这之后的填报和审核需要重新办理。</li>
                <li>这之后产生的办理记录、已签发的正式版和审计记录会保留，不会被抹掉。</li>
                <li>恢复后所有人需要重新选择身份登录。</li>
              </ul>
            </Notice>
            <Field label="请输入「恢复」两个字以确认" required>
              <input className={inputCls} value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="恢复" disabled={restoring} autoFocus />
            </Field>
            {restoreError ? (
              <>
                <ErrorState error={restoreError} compact />
                <div className="text-caption text-ink-2">这次没有恢复成功，当前数据没有变化。</div>
              </>
            ) : null}
          </>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
