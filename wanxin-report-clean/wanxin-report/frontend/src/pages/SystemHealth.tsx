// 系统健康：服务与模型（接口 1）、模式切换（接口 37，仅主管）、自检（接口 2）、工具（接口 36）、轨迹（接口 28/29）。
import { useState } from 'react';
import { CheckCircle2, RefreshCw, XCircle } from 'lucide-react';
import { api } from '../api';
import type { ApiError, Health, ModelConfig, ToolInfo } from '../api';
import { useApp } from '../app-context';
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
  Modal,
  ModeBadge,
  Notice,
  OUTCOME_TEXT,
  PageHeader,
  Pager,
  TableWrap,
  fmtTime,
  inputCls,
  toApiError,
  useAsync,
} from '../ui';
import { TraceModal } from './Audit';

const MODE_EXPLAIN: Record<string, string> = {
  live: '正在使用真实模型。',
  mock: '模拟模式，不连接外部模型，数字仍为真实计算。',
  fallback: '模型暂不可用，已切换为规则模式，数字不受影响。',
};
const REASON_TEXT: Record<string, string> = {
  NO_KEY: '未配置密钥',
  BAD_KEY: '密钥无效',
  NETWORK: '网络不通',
  TIMEOUT: '响应超时',
  FORCED_MOCK: '已指定模拟模式',
};
const CHECK_TEXT: Record<string, string> = {
  db_wal: '运行库（写入模式、完整性、磁盘空间）',
  raw_files: '原始文件',
  import: '数据导入',
  backup_dir: '备份（目录与最近一份）',
  audit_archive: '审计归档',
  frontend_dist: '页面文件',
  model: '模型',
  listen_addr: '监听地址',
};
const IDENTITY_TEXT: Record<string, string> = { line_a: 'A 线填报员', line_b: 'B 线填报员', supervisor: '生产主管', manager: '管理人员' };
const PAGE_SIZE = 20;

function toolPurpose(t: ToolInfo): string {
  for (const k of ['description', 'title', 'intent']) {
    const v = t[k];
    if (typeof v === 'string' && v) return v;
  }
  return '—';
}
function toolWrites(t: ToolInfo): boolean {
  return t.write === true || t.is_write === true;
}

export default function SystemHealth() {
  const { role, health: ctxHealth, refreshHealth, toast } = useApp();
  const isSup = role === 'supervisor';

  const hs = useAsync<Health>(() => api.health(), []);
  const health = hs.data ?? ctxHealth;
  const checks = useAsync(() => api.selfcheck(), []);
  const tools = useAsync(() => api.tools(), []);
  const [page, setPage] = useState(1);
  const traces = useAsync(() => api.traces({ page, page_size: PAGE_SIZE }), [page]);
  const [traceId, setTraceId] = useState<string | null>(null);

  const [modeTarget, setModeTarget] = useState<'mock' | 'auto' | null>(null);
  const [switching, setSwitching] = useState(false);
  const [modeError, setModeError] = useState<ApiError | null>(null);

  const recheck = () => {
    refreshHealth();
    hs.reload();
  };

  const [cfgOpen, setCfgOpen] = useState(false);
  const [cfg, setCfg] = useState<ModelConfig | null>(null);
  const [cfgForm, setCfgForm] = useState({ base_url: '', model: '', api_key: '' });
  const [cfgSaving, setCfgSaving] = useState(false);
  const [cfgError, setCfgError] = useState<ApiError | null>(null);
  const openCfg = async () => {
    setCfgError(null);
    setCfg(null);
    setCfgOpen(true);
    try {
      const c = await api.modelConfig();
      setCfg(c);
      setCfgForm({ base_url: c.base_url, model: c.model, api_key: '' });
    } catch (e) {
      setCfgError(toApiError(e));
    }
  };
  const saveCfg = async () => {
    setCfgSaving(true);
    setCfgError(null);
    try {
      const r = await api.setModelConfig({ base_url: cfgForm.base_url.trim(), model: cfgForm.model.trim(), api_key: cfgForm.api_key.trim() || undefined });
      const m = r.model;
      if (m.mode === 'live') toast('已保存，模型连接正常', 'success');
      else if (m.mode === 'mock') toast('已保存。现在是模拟模式，恢复自动模式后才会调用模型', 'info');
      else toast(`已保存，但没有连上：${m.message || '请检查地址、密钥和网络'}`, 'warning');
      setCfgOpen(false);
      recheck();
    } catch (e) {
      setCfgError(toApiError(e));
    } finally {
      setCfgSaving(false);
    }
  };

  const switchMode = async () => {
    if (!modeTarget) return;
    setSwitching(true);
    setModeError(null);
    try {
      await api.setModelMode(modeTarget);
      toast(modeTarget === 'mock' ? '已切到模拟模式' : '已恢复自动模式', 'success');
      setModeTarget(null);
      recheck();
    } catch (e) {
      setModeError(toApiError(e));
    } finally {
      setSwitching(false);
    }
  };

  const model = health?.model;
  const checkItems = checks.data?.items ?? [];
  const toolList = tools.data ?? [];
  const traceRows = traces.data?.items ?? [];

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title="系统健康" desc="服务、模型、自检结果和最近的执行轨迹都在这里。" />

      <Card
        title="服务与模型"
        actions={
          <Button size="sm" icon={<RefreshCw size={12} aria-hidden />} loading={hs.loading} onClick={recheck}>
            重新检查
          </Button>
        }
      >
        {hs.error && !health ? (
          <ErrorState error={hs.error} onRetry={recheck} />
        ) : !health ? (
          <Loading text="正在检查服务状态…" />
        ) : (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            <div className="min-w-0">
              <div className="mb-2 text-body font-semibold">服务</div>
              <KV
                items={[
                  ['服务状态', health.status === 'ok' ? <Badge tone="success">正常</Badge> : <Badge tone="danger">{health.status || '异常'}</Badge>],
                  ['数据库', health.db === 'ok' ? <Badge tone="success">正常</Badge> : (health.db ?? '—')],
                  ['服务版本', health.version ?? '—'],
                  ['接口版本', health.contract_version ?? '—'],
                  ['统计截止日', health.cutoff_date ?? '—'],
                ]}
              />
            </div>
            <div className="min-w-0">
              <div className="mb-2 text-body font-semibold">模型</div>
              {model ? (
                <KV
                  items={[
                    [
                      '模式',
                      <span className="flex flex-wrap items-center gap-2">
                        <ModeBadge mode={model.mode} />
                        <span className="text-caption text-ink-2">{MODE_EXPLAIN[model.mode] ?? ''}</span>
                      </span>,
                    ],
                    ['原因', model.reason ? (REASON_TEXT[model.reason] ?? model.reason) : '—'],
                    ['说明', model.message || '—'],
                    ['模型名称', model.model ? <span className="break-all">{model.model}</span> : '—'],
                    ['最近检查', fmtTime(model.last_check_at)],
                  ]}
                />
              ) : (
                <div className="text-caption text-ink-2">服务没有返回模型状态，请点「重新检查」。</div>
              )}
            </div>
          </div>
        )}
      </Card>

      {isSup ? (
        <Card
          title="模型模式"
          desc="只有生产主管可以切换。无论哪种模式，报表数字都由系统计算，不受影响。"
          actions={
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" onClick={openCfg}>模型设置</Button>
              {health?.model?.mode === 'mock' ? (
                <Button onClick={() => { setModeError(null); setModeTarget('auto'); }}>恢复自动模式</Button>
              ) : (
                <Button onClick={() => { setModeError(null); setModeTarget('mock'); }}>切到模拟模式</Button>
              )}
            </div>
          }
        />
      ) : null}

      <Card
        title="系统自检"
        actions={
          <Button size="sm" icon={<RefreshCw size={12} aria-hidden />} loading={checks.loading} onClick={checks.reload}>
            重新自检
          </Button>
        }
      >
        {checks.loading ? (
          <Loading text="正在自检…" />
        ) : checks.error ? (
          <ErrorState error={checks.error} onRetry={checks.reload} />
        ) : checkItems.length === 0 ? (
          <Empty title="没有自检结果" hint="服务没有返回自检项，请点「重新自检」。" />
        ) : (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {checkItems.map((c) => (
              <li key={c.key} className="flex min-w-0 items-start gap-2 text-body">
                {c.ok ? (
                  <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-success" aria-label="通过" />
                ) : (
                  <XCircle size={16} className="mt-0.5 shrink-0 text-danger" aria-label="未通过" />
                )}
                <span className="shrink-0 font-semibold">{CHECK_TEXT[c.key] ?? c.key}</span>
                <span className="min-w-0 break-words text-ink-2">{c.message}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="我能用的工具" desc="对话时系统只会在这些工具里选，写操作一律先预览再二次确认。" pad={0}>
        {tools.loading ? (
          <Loading />
        ) : tools.error ? (
          <div className="p-4">
            <ErrorState error={tools.error} onRetry={tools.reload} />
          </div>
        ) : toolList.length === 0 ? (
          <Empty title="当前身份没有可用工具" hint="换成其他身份后再来看，或到「使用帮助」了解各身份能做什么。" />
        ) : (
          <TableWrap>
            <thead>
              <tr>
                <th>工具名</th>
                <th>用途</th>
                <th>是否改数据</th>
              </tr>
            </thead>
            <tbody>
              {toolList.map((t) => (
                <tr key={t.name}>
                  <td className="font-mono text-caption break-all">{t.name}</td>
                  <td className="min-w-48 break-words">{toolPurpose(t)}</td>
                  <td>{toolWrites(t) ? <Badge tone="warning">会改数据，需二次确认</Badge> : <Badge>只读</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>

      <Card title="最近的执行轨迹" desc={isSup ? '可查看所有身份的轨迹。' : '非主管只能看到自己的轨迹。'} pad={0}>
        {traces.loading ? (
          <Loading />
        ) : traces.error ? (
          <div className="p-4">
            <ErrorState error={traces.error} onRetry={traces.reload} />
          </div>
        ) : traceRows.length === 0 ? (
          <Empty title="还没有执行轨迹" hint="到「工作台」发一句话，或做一次审核、签发，就会在这里留下轨迹。" />
        ) : (
          <>
            <TableWrap>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>轨迹编号</th>
                  <th>身份</th>
                  <th>入口</th>
                  <th>办的事</th>
                  <th>结果</th>
                  <th>模式</th>
                  <th>耗时</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {traceRows.map((t) => (
                  <tr key={t.trace_id}>
                    <td className="whitespace-nowrap">{fmtTime(t.started_at)}</td>
                    <td className="font-mono text-caption break-all">{t.trace_id}</td>
                    <td className="whitespace-nowrap">{t.identity_id ? (IDENTITY_TEXT[t.identity_id] ?? t.identity_id) : '—'}</td>
                    <td className="break-all">{t.entry ?? '—'}</td>
                    <td className="break-all">{t.intent ?? '—'}</td>
                    <td className="whitespace-nowrap">{t.outcome ? (OUTCOME_TEXT[t.outcome] ?? t.outcome) : '—'}</td>
                    <td>{t.mode ? <ModeBadge mode={t.mode} /> : '—'}</td>
                    <td className="whitespace-nowrap">{typeof t.duration_ms === 'number' ? `${t.duration_ms} 毫秒` : '—'}</td>
                    <td>
                      <Button size="sm" variant="ghost" onClick={() => setTraceId(t.trace_id)}>
                        查看
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
            <Pager page={page} pageSize={PAGE_SIZE} total={traces.data?.total ?? 0} onPage={setPage} />
          </>
        )}
      </Card>

      <Modal
        open={cfgOpen}
        title="模型设置"
        onClose={() => (cfgSaving ? undefined : setCfgOpen(false))}
        footer={
          <>
            <Button onClick={() => setCfgOpen(false)} disabled={cfgSaving}>取消</Button>
            <Button variant="primary" loading={cfgSaving} disabled={!cfg} onClick={saveCfg}>保存并测试连接</Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          {cfgError ? <ErrorState error={cfgError} compact /> : null}
          {!cfg && !cfgError ? <Loading /> : null}
          {cfg ? (
            <>
              <Field label="模型地址" hint="兼容 Chat Completions 的接口地址，例如 https://api.deepseek.com">
                <input className={inputCls} value={cfgForm.base_url} onChange={(e) => setCfgForm({ ...cfgForm, base_url: e.target.value })} />
              </Field>
              <Field label="模型名称" hint="例如 deepseek-chat">
                <input className={inputCls} value={cfgForm.model} onChange={(e) => setCfgForm({ ...cfgForm, model: e.target.value })} />
              </Field>
              <Field label="密钥" hint={cfg.key_set ? '已有密钥。留空表示不更换；这里不会显示已保存的密钥。' : '还没有密钥，请填写。'}>
                <input
                  type="password"
                  autoComplete="off"
                  className={inputCls}
                  placeholder={cfg.key_set ? '留空则沿用现有密钥' : '粘贴密钥'}
                  value={cfgForm.api_key}
                  onChange={(e) => setCfgForm({ ...cfgForm, api_key: e.target.value })}
                />
              </Field>
              <div className="text-caption text-ink-2">
                保存后立即生效，并写入本机的配置文件（{cfg.env_file}），重启后仍然有效。密钥只保存在这台电脑上，不进审计和日志。
              </div>
              {cfg.forced_mock ? (
                <Notice tone="warning">当前启动参数强制使用模拟模式（WX_FORCE_MOCK=1），保存后也不会调用模型；去掉这一项并重启后生效。</Notice>
              ) : null}
            </>
          ) : null}
        </div>
      </Modal>
      <TraceModal traceId={traceId} onClose={() => setTraceId(null)} />

      <ConfirmDialog
        open={!!modeTarget}
        title={modeTarget === 'mock' ? '切到模拟模式？' : '恢复自动模式？'}
        busy={switching}
        error={modeError}
        confirmText="确认切换"
        onConfirm={switchMode}
        onCancel={() => setModeTarget(null)}
      >
        {modeTarget === 'mock' ? (
          <Notice>模拟模式不调用外部模型，对话回复改用固定话术；日报、报表的数字仍由系统计算，不受影响。</Notice>
        ) : (
          <Notice>自动模式下，配置了可用密钥就使用真实模型，否则自动改用规则模式；数字同样不受影响。</Notice>
        )}
        <div className="text-caption text-ink-2">切换会记入审计。</div>
      </ConfirmDialog>
    </div>
  );
}
