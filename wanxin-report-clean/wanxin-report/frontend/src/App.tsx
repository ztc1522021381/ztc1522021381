// 应用外壳：身份选择（登录）、顶栏（身份快捷切换、服务灯、模型灯、退出）、左侧按角色导航、3 步导览。
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import {
  Activity,
  BookOpen,
  ChevronDown,
  CircleHelp,
  ClipboardList,
  DatabaseBackup,
  FileCheck2,
  FileSearch,
  History,
  ListChecks,
  LogOut,
  Menu,
  MessageSquare,
  ScrollText,
  UserRound,
  X,
} from 'lucide-react';
import { ApiError, api, identityName, setAuthLostHandler, unwrap } from './api';
import type { AuthMode, Health, Identity, Role } from './api';
import { AppContext } from './app-context';
import type { AppCtx, PageKey } from './app-context';
import { Button, ErrorState, Field, Loading, Modal, Notice, cx, inputCls, toApiError } from './ui';
import { setCutoff } from './pages/daily/dates';
import type { Tone } from './ui';
import Workbench from './pages/Workbench';
import Daily from './pages/Daily';
import ReportPreview from './pages/ReportPreview';
import Published from './pages/Published';
import Policies from './pages/Policies';
import OaRecords from './pages/OaRecords';
import Cleaning from './pages/Cleaning';
import Audit from './pages/Audit';
import Backups from './pages/Backups';
import SystemHealth from './pages/SystemHealth';
import Help from './pages/Help';

const PRODUCT = '万新电气 · 生产运营报表';
const TOUR_KEY = 'wx_report_tour_done';

interface NavItem {
  key: PageKey;
  label: string;
  icon: ReactNode;
}
const ICON = { size: 16, 'aria-hidden': true } as const;

/** 按角色给出导航：无权页面不出现在导航 */
export function navFor(role: Role): { main: NavItem[]; more: NavItem[] } {
  const workbench: NavItem = { key: 'workbench', label: '工作台', icon: <MessageSquare {...ICON} /> };
  const help: NavItem = { key: 'help', label: '使用帮助', icon: <CircleHelp {...ICON} /> };
  if (role === 'filler') {
    return {
      main: [
        workbench,
        { key: 'daily', label: '本线日报', icon: <ClipboardList {...ICON} /> },
        { key: 'kb', label: '制度', icon: <BookOpen {...ICON} /> },
        { key: 'oa', label: '办理记录', icon: <History {...ICON} /> },
      ],
      more: [help],
    };
  }
  if (role === 'manager') {
    return {
      main: [
        workbench,
        { key: 'published', label: '正式报表', icon: <FileCheck2 {...ICON} /> },
        { key: 'kb', label: '公开制度', icon: <BookOpen {...ICON} /> },
      ],
      more: [help],
    };
  }
  return {
    main: [
      workbench,
      { key: 'daily', label: '日报', icon: <ClipboardList {...ICON} /> },
      { key: 'preview', label: '报表预览与签发', icon: <FileSearch {...ICON} /> },
      { key: 'published', label: '正式报表', icon: <FileCheck2 {...ICON} /> },
      { key: 'kb', label: '制度', icon: <BookOpen {...ICON} /> },
      { key: 'oa', label: '办理记录', icon: <History {...ICON} /> },
    ],
    more: [
      { key: 'cleaning', label: '清洗报告', icon: <ListChecks {...ICON} /> },
      { key: 'audit', label: '审计', icon: <ScrollText {...ICON} /> },
      { key: 'backup', label: '备份', icon: <DatabaseBackup {...ICON} /> },
      { key: 'health', label: '系统健康', icon: <Activity {...ICON} /> },
      help,
    ],
  };
}

const FALLBACK_IDENTITIES: Identity[] = [
  { identity_id: 'line_a', role: 'filler', line_id: 'A', display_name: 'A 线填报员' },
  { identity_id: 'line_b', role: 'filler', line_id: 'B', display_name: 'B 线填报员' },
  { identity_id: 'supervisor', role: 'supervisor', line_id: null, display_name: '生产主管' },
  { identity_id: 'manager', role: 'manager', line_id: null, display_name: '管理人员' },
];
const IDENTITY_DESC: Record<string, string> = {
  line_a: '填报、修改、提交 A 线日报；看本线审核状态与退回意见。',
  line_b: '填报、修改、提交 B 线日报；看本线审核状态与退回意见。',
  supervisor: '看两线日报，审核或退回；预览并签发周报、月报。',
  manager: '只看已签发的正式周报、月报和公开制度。',
};

function pageFromHash(): PageKey | null {
  const m = /^#\/([a-z]+)/.exec(window.location.hash);
  return m ? (m[1] as PageKey) : null;
}

// ───────── 顶栏状态：只留一个，显示当前最需要知道的那件事 ─────────
function statusOf(health: Health | null, down: boolean): { color: string; label: string; title: string } {
  if (down) return { color: 'bg-danger', label: '服务未连接', title: '连不上本机服务，请确认服务已启动。' };
  if (!health) return { color: 'bg-ink-3', label: '正在检查', title: '正在检查服务状态。' };
  if (health.status !== 'ok') return { color: 'bg-warning', label: '服务异常', title: '服务有异常，请到「系统健康」查看。' };
  const mode = health.model?.mode;
  const msg = health.model?.message;
  if (mode === 'fallback' && health.model?.reason === 'NO_KEY') return { color: 'bg-warning', label: '未配置模型', title: '还没有配置模型密钥，现在按规则回答，数字不受影响。生产主管可在「系统健康」里点「模型设置」填写。' };
  if (mode === 'fallback') return { color: 'bg-warning', label: '模型暂不可用', title: msg || '模型暂不可用，已切换为规则模式，数字不受影响。' };
  if (mode === 'mock') return { color: 'bg-info', label: '模拟模式', title: `服务正常。${msg || '模拟模式：不连接外部模型，数字仍为真实计算。'}` };
  return { color: 'bg-success', label: '运行正常', title: `服务正常。${msg || '正在使用真实模型。'}` };
}
function HealthLights({ health, down, onOpen }: { health: Health | null; down: boolean; onOpen?: () => void }) {
  const s = statusOf(health, down);
  return (
    <button
      type="button"
      title={onOpen ? `${s.title} 点开看详情。` : s.title}
      aria-label={`运行状态：${s.label}`}
      onClick={onOpen}
      className="press inline-flex h-8 shrink-0 cursor-pointer items-center gap-2 rounded-full border-0 bg-transparent px-3 text-caption text-ink-2 hover:bg-ink/[0.06]"
    >
      <span className={cx('h-2 w-2 rounded-full', s.color)} aria-hidden />
      <span className="hidden whitespace-nowrap sm:inline">{s.label}</span>
    </button>
  );
}

// ───────── 3 步导览 ─────────
const TOUR_STEPS = [
  { title: '第 1 步：选一个身份', body: '身份选择页有 4 张卡片，点一下就进入，不需要口令。进入后随时可以在右上角换成别的身份。' },
  { title: '第 2 步：点示例，或直接说话', body: '工作台首屏有 3 个示例，点一下就会运行。也可以在输入框里用平常的话说，比如「补报 12 月 2 日的生产情况」。' },
  { title: '第 3 步：看结果，再确认', body: '每条回复下面可以展开「执行轨迹」，看系统这一次是怎么一步步处理的。提交、审核、签发这类操作会先给预览，你点「确认」才会生效。' },
];
function Tour({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (open) setStep(0);
  }, [open]);
  const last = step === TOUR_STEPS.length - 1;
  return (
    <Modal
      open={open}
      title="3 步上手"
      onClose={onClose}
      width={480}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            跳过
          </Button>
          {step > 0 ? <Button onClick={() => setStep(step - 1)}>上一步</Button> : null}
          <Button variant="primary" onClick={() => (last ? onClose() : setStep(step + 1))}>
            {last ? '开始使用' : '下一步'}
          </Button>
        </>
      }
    >
      <div className="mb-3 flex items-center gap-2" aria-hidden>
        {TOUR_STEPS.map((s, i) => (
          <span key={s.title} className={cx('h-1 flex-1 rounded-full', i <= step ? 'bg-accent' : 'bg-neutral-soft')} />
        ))}
      </div>
      <div className="text-card-title font-semibold">{TOUR_STEPS[step].title}</div>
      <p className="m-0 mt-2 text-body text-ink-2">{TOUR_STEPS[step].body}</p>
      <p className="m-0 mt-3 text-caption text-ink-3">
        {step + 1} / {TOUR_STEPS.length} · 之后可在「使用帮助」里重新打开
      </p>
    </Modal>
  );
}

// ───────── 修改口令（账号口令方式）─────────
function PasswordDialog({ open, forced, onClose, onDone }: { open: boolean; forced: boolean; onClose: () => void; onDone: () => void }) {
  const [oldPw, setOldPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [again, setAgain] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) {
      setOldPw('');
      setNewPw('');
      setAgain('');
      setError(null);
    }
  }, [open]);
  const submit = async () => {
    if (newPw !== again) {
      setError('两次输入的新口令不一致。');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.changePassword(oldPw, newPw);
      onDone();
    } catch (e) {
      const err = toApiError(e);
      setError(`${err.message}${err.nextStep ? ` ${err.nextStep}` : ''}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open={open}
      title={forced ? '请先修改口令' : '修改口令'}
      onClose={forced ? () => undefined : onClose}
      width={420}
      footer={
        <>
          {forced ? null : (
            <Button variant="ghost" onClick={onClose}>
              取消
            </Button>
          )}
          <Button variant="primary" loading={busy} disabled={!oldPw || !newPw || !again} onClick={() => void submit()}>
            保存新口令
          </Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {forced ? <Notice tone="warning">首次登录或口令被重置后，需要先换成自己的口令才能继续使用。</Notice> : null}
        <Field label={forced ? '初始口令' : '原口令'} required>
          <input type="password" autoComplete="current-password" className={inputCls} value={oldPw} onChange={(e) => setOldPw(e.target.value)} />
        </Field>
        <Field label="新口令" hint="8 到 64 位，同时包含字母和数字，不能和账号相同。" required>
          <input type="password" autoComplete="new-password" className={inputCls} value={newPw} onChange={(e) => setNewPw(e.target.value)} />
        </Field>
        <Field label="再输一次新口令" required>
          <input type="password" autoComplete="new-password" className={inputCls} value={again} onChange={(e) => setAgain(e.target.value)} />
        </Field>
        {error ? <Notice tone="danger">{error}</Notice> : null}
        <button type="submit" hidden aria-hidden />
      </form>
    </Modal>
  );
}

// ───────── 账号口令 / 统一登录入口 ─────────
function AccountLogin({ mode, busy, onSubmit }: { mode: AuthMode; busy: boolean; onSubmit: (username?: string, password?: string) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  if (mode === 'sso') {
    return (
      <div className="mt-4 mat-glass rounded-card p-4">
        <p className="m-0 text-body text-ink-2">本系统已接入公司统一登录。请先在统一登录入口完成登录，再点下面的按钮进入。</p>
        <div className="mt-3">
          <Button variant="primary" loading={busy} onClick={() => onSubmit()}>
            通过统一登录进入
          </Button>
        </div>
      </div>
    );
  }
  return (
    <form
      className="mt-4 flex max-w-sm flex-col gap-3 mat-glass rounded-card p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (username.trim() && password) onSubmit(username.trim(), password);
      }}
    >
      <Field label="账号" required>
        <input className={inputCls} autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} />
      </Field>
      <Field label="口令" required>
        <input type="password" className={inputCls} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
      </Field>
      <div>
        <Button type="submit" variant="primary" loading={busy} disabled={!username.trim() || !password}>
          登录
        </Button>
      </div>
      <p className="m-0 text-caption text-ink-3">没有账号或忘记口令，请联系系统维护人员。连续输错 5 次会锁定 15 分钟。</p>
    </form>
  );
}

// ───────── 身份选择（登录）页 ─────────
function LoginPage({
  identities,
  authMode,
  busyId,
  error,
  notice,
  health,
  down,
  onPick,
  onAccount,
  onTour,
}: {
  identities: Identity[];
  authMode: AuthMode;
  busyId: string | null;
  error: ApiError | null;
  notice: string | null;
  health: Health | null;
  down: boolean;
  onPick: (id: string) => void;
  onAccount: (username?: string, password?: string) => void;
  onTour: () => void;
}) {
  const demo = authMode === 'demo';
  return (
    <div className="flex min-h-screen flex-col">
      <header className="mat-frost sticky top-0 z-40 flex h-12 items-center justify-between gap-2 border-b border-ink/[0.07] px-4">
        <div className="min-w-0 truncate text-body font-semibold">{PRODUCT}</div>
        <HealthLights health={health} down={down} />
      </header>
      <main className="mx-auto w-full max-w-4xl flex-1 p-4 md:p-6">
        <h1 className="m-0 mt-4 text-page-title font-semibold">{demo ? '请选择身份进入' : '请登录'}</h1>
        <p className="m-0 mt-1 text-body text-ink-2">
          用一句话补报日报、审核签发周报月报、回查正式版、问制度口径。
          {demo ? '点下面任意一张卡片即可进入，不需要口令。' : '每人使用自己的账号，操作会记到本人名下。'}
        </p>
        <div className="mt-4 flex flex-col gap-3">
          {notice ? <Notice tone="warning">{notice}</Notice> : null}
          {down ? (
            <Notice tone="danger" title="连不上本机服务">
              下一步：请确认服务已启动（双击启动脚本），页面会自动重新连接。
            </Notice>
          ) : null}
          {error ? <ErrorState error={error} /> : null}
        </div>
        {demo ? null : <AccountLogin mode={authMode} busy={busyId !== null} onSubmit={onAccount} />}
        <div className={cx('mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2', !demo && 'hidden')}>
          {identities.map((it) => (
            <button
              key={it.identity_id}
              type="button"
              disabled={busyId !== null}
              onClick={() => onPick(it.identity_id)}
              className="mat-glass press flex min-w-0 cursor-pointer items-start gap-3 rounded-card p-4 text-left hover:bg-white/90 disabled:cursor-wait disabled:opacity-60"
            >
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent">
                <UserRound size={20} aria-hidden />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-card-title font-semibold text-ink">{identityName(it)}</span>
                <span className="mt-1 block text-body text-ink-2">{IDENTITY_DESC[it.identity_id] ?? ''}</span>
                <span className="mt-2 block text-caption text-accent">{busyId === it.identity_id ? '正在进入…' : '点击进入'}</span>
              </span>
            </button>
          ))}
        </div>
        <div className="mt-6 flex flex-wrap items-center gap-2 text-caption text-ink-2">
          <Button size="sm" onClick={onTour}>
            第一次用？看 3 步导览
          </Button>
          {demo ? <span>进入后可随时在右上角切换身份。</span> : null}
        </div>
      </main>
    </div>
  );
}

interface ToastItem {
  id: number;
  text: string;
  tone: Tone;
}

export default function App() {
  const [phase, setPhase] = useState<'boot' | 'login' | 'app'>('boot');
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [identities, setIdentities] = useState<Identity[]>(FALLBACK_IDENTITIES);
  const [sessionKey, setSessionKey] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loginError, setLoginError] = useState<ApiError | null>(null);
  const [loginNotice, setLoginNotice] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState(false);
  const [page, setPage] = useState<PageKey>('workbench');
  const [params, setParams] = useState<Record<string, string>>({});
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [tourOpen, setTourOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [switcher, setSwitcher] = useState(false);
  const [bannerOff, setBannerOff] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);
  const authMode: AuthMode = health?.auth_mode ?? 'demo';
  const demo = authMode === 'demo';
  const toastSeq = useRef(0);

  const toast = useCallback<AppCtx['toast']>((text, tone = 'success') => {
    const id = ++toastSeq.current;
    setToasts((list) => [...list, { id, text, tone }]);
    window.setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 4000);
  }, []);

  const refreshHealth = useCallback(() => {
    api.health().then(
      (h) => {
        setCutoff(h.cutoff_date);
        setHealth(h);
        setDown(false);
      },
      () => setDown(true),
    );
  }, []);

  // 启动：健康、身份清单、已有会话
  useEffect(() => {
    refreshHealth();
    const timer = window.setInterval(refreshHealth, 20000);
    api.identities().then(
      (list) => list.length > 0 && setIdentities(list),
      () => undefined,
    );
    api.me().then(
      (d) => {
        const me = unwrap<Identity>(d, 'identity');
        if (me?.identity_id && me.role) {
          setIdentity(me);
          setPhase('app');
        } else {
          setPhase('login');
        }
      },
      () => setPhase('login'),
    );
    let seen = false;
    try {
      seen = window.localStorage.getItem(TOUR_KEY) === '1';
    } catch {
      seen = false;
    }
    if (!seen) setTourOpen(true);
    return () => window.clearInterval(timer);
  }, [refreshHealth]);

  const backToLogin = useCallback((message: string | null) => {
    setIdentity(null);
    setPhase('login');
    setLoginNotice(message);
    setLoginError(null);
    setSwitcher(false);
    setDrawer(false);
    setParams({});
  }, []);

  // 会话失效：回登录页并提示重新登录
  useEffect(() => {
    setAuthLostHandler((err) => backToLogin(demo ? `${err.message}${err.nextStep ? ` ${err.nextStep}` : ' 请重新选择身份。'}` : `${err.message} 请重新登录。`));
    return () => setAuthLostHandler(null);
  }, [backToLogin, demo]);

  const allowed = useMemo(() => {
    if (!identity) return new Set<PageKey>();
    const nav = navFor(identity.role);
    const keys = [...nav.main, ...nav.more].map((n) => n.key);
    return new Set<PageKey>([...keys, 'health', 'help']);
  }, [identity]);

  const go = useCallback<AppCtx['go']>(
    (next, nextParams) => {
      if (!allowed.has(next)) return;
      setPage(next);
      setParams(nextParams ?? {});
      setDrawer(false);
      if (window.location.hash !== `#/${next}`) window.history.replaceState(null, '', `#/${next}`);
      window.scrollTo(0, 0);
    },
    [allowed],
  );

  // 登录 / 切换身份：切换即重新登录，对话与待确认项随页面整体重建而清空
  const login = useCallback(
    async (id: string, switching: boolean, cred?: { username?: string; password?: string }) => {
      setBusyId(id);
      setLoginError(null);
      setSwitcher(false);
      try {
        const d = cred ? await api.loginAccount(cred.username, cred.password) : await api.login(id);
        let me = unwrap<Identity>(d, 'identity');
        try {
          const fresh = unwrap<Identity>(await api.me(), 'identity');
          if (fresh?.identity_id) me = { ...me, ...fresh };
        } catch {
          /* 取不到也不影响进入 */
        }
        if (!cred && (!me?.identity_id || !me.role)) {
          const known = FALLBACK_IDENTITIES.find((x) => x.identity_id === id);
          me = { ...(known as Identity), ...(me ?? {}) } as Identity;
        }
        setIdentity(me);
        setSessionKey((k) => k + 1);
        setPage('workbench');
        setParams({});
        window.history.replaceState(null, '', '#/workbench');
        setLoginNotice(null);
        setPhase('app');
        setBannerOff(false);
        if (switching) toast(`已切换为「${identityName(me)}」，对话与待确认的操作已清空。`, 'info');
        refreshHealth();
      } catch (e) {
        const err = toApiError(e);
        if (switching) toast(`${err.message}${err.nextStep ? ` ${err.nextStep}` : ''}`, 'danger');
        else setLoginError(err);
      } finally {
        setBusyId(null);
      }
    },
    [refreshHealth, toast],
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* 会话可能已失效，直接回身份选择页 */
    }
    backToLogin(demo ? '已退出。请选择身份重新进入。' : '已退出。');
  }, [backToLogin, demo]);

  // 刷新后保留所在页（仅限有权页面）
  useEffect(() => {
    if (phase !== 'app') return;
    const fromHash = pageFromHash();
    if (fromHash && allowed.has(fromHash)) setPage(fromHash);
    const onHash = () => {
      const p = pageFromHash();
      if (p && allowed.has(p)) {
        setPage(p);
        setParams({});
      }
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, [phase, allowed]);

  const closeTour = useCallback(() => {
    setTourOpen(false);
    try {
      window.localStorage.setItem(TOUR_KEY, '1');
    } catch {
      /* 存不了也不影响使用 */
    }
  }, []);

  const toastLayer = (
    <div className="pointer-events-none fixed top-14 right-4 left-4 z-[60] flex flex-col items-end gap-2" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className="mat-frost-pop pointer-events-auto w-full max-w-sm rounded-card animate-fade-in">
          <Notice tone={t.tone}>{t.text}</Notice>
        </div>
      ))}
    </div>
  );

  if (phase === 'boot') {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loading text="正在打开生产运营报表…" />
      </div>
    );
  }

  if (phase === 'login' || !identity) {
    return (
      <>
        <LoginPage
          identities={identities}
          authMode={authMode}
          onAccount={(username, password) => void login('account', false, { username, password })}
          busyId={busyId}
          error={loginError}
          notice={loginNotice}
          health={health}
          down={down}
          onPick={(id) => void login(id, false)}
          onTour={() => setTourOpen(true)}
        />
        <Tour open={tourOpen} onClose={closeTour} />
        {toastLayer}
      </>
    );
  }

  const nav = navFor(identity.role);
  const displayName = identityName(identity);
  const current: PageKey = allowed.has(page) ? page : 'workbench';
  const ctx: AppCtx = {
    identity,
    role: identity.role,
    displayName,
    health,
    refreshHealth,
    page: current,
    params,
    go,
    toast,
    endSession: (message) => backToLogin(message),
    openTour: () => setTourOpen(true),
  };

  const navButton = (item: NavItem) => {
    const active = current === item.key;
    return (
      <button
        key={item.key}
        type="button"
        onClick={() => go(item.key)}
        aria-current={active ? 'page' : undefined}
        className={cx(
          'press flex h-9 w-full cursor-pointer items-center gap-3 rounded-control border-0 px-3 text-left text-body',
          active ? 'nav-on font-semibold text-ink' : 'bg-transparent text-ink-2 hover:bg-ink/[0.05] hover:text-ink',
        )}
      >
        <span className={cx('flex h-4 w-4 shrink-0 items-center justify-center', active ? 'text-accent' : 'text-ink-3')}>{item.icon}</span>
        <span className="min-w-0 truncate">{item.label}</span>
      </button>
    );
  };
  const navBody = (
    <nav className="flex flex-col gap-1 p-3" aria-label="主导航">
      {nav.main.map(navButton)}
      <div className="mx-3 mt-3 mb-1 border-t border-ink/[0.07] pt-3 text-caption text-ink-3">{identity.role === 'supervisor' ? '管理与帮助' : '帮助'}</div>
      {nav.more.map(navButton)}
    </nav>
  );

  const fallbackBanner = health?.model?.mode === 'fallback' && !bannerOff;

  return (
    <AppContext.Provider value={ctx}>
      <div className="flex min-h-screen flex-col">
        <header className="mat-frost sticky top-0 z-40 flex h-12 items-center gap-2 border-b border-ink/[0.07] px-2 md:px-4">
          <button
            type="button"
            aria-label="打开导航"
            onClick={() => setDrawer(true)}
            className="flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center press rounded-control border-0 bg-transparent text-ink hover:bg-ink/[0.06] md:hidden"
          >
            <Menu size={16} aria-hidden />
          </button>
          <div className="min-w-0 flex-1 truncate text-body font-semibold">
            <span className="hidden sm:inline">{PRODUCT}</span>
            <span className="sm:hidden">生产报表</span>
          </div>
          <HealthLights health={health} down={down} onOpen={() => go('health')} />
          <div className="relative">
            <button
              type="button"
              onClick={() => setSwitcher((v) => !v)}
              aria-haspopup="menu"
              aria-expanded={switcher}
              title={demo ? '切换身份' : '账号'}
              className="btn btn-default flex h-8 max-w-40 cursor-pointer items-center gap-2 rounded-control border px-3 text-body sm:max-w-none"
            >
              <UserRound size={16} className="shrink-0 text-accent" aria-hidden />
              <span className="min-w-0 truncate">{busyId ? '切换中…' : displayName}</span>
              <ChevronDown size={12} className="shrink-0" aria-hidden />
            </button>
            {switcher ? (
              <>
                <div className="fixed inset-0 z-40" onClick={() => setSwitcher(false)} aria-hidden />
                <div role="menu" className="absolute right-0 z-50 mt-1 w-64 max-w-[calc(100vw-16px)] mat-frost-pop origin-top-right rounded-card p-1 animate-fade-in">
                  <div className="px-3 py-2 text-caption text-ink-2">
                    {demo ? '切换身份（切换后对话与待确认的操作会清空）' : `账号：${identity.identity_id}`}
                  </div>
                  {authMode === 'account' ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setSwitcher(false);
                        setPwOpen(true);
                      }}
                      className="press flex w-full cursor-pointer items-center rounded-control border-0 bg-transparent px-3 py-2 text-left text-body text-ink hover:bg-ink/[0.06]"
                    >
                      修改口令
                    </button>
                  ) : null}
                  {(demo ? identities : []).map((it) => {
                    const isCurrent = it.identity_id === identity.identity_id;
                    return (
                      <button
                        key={it.identity_id}
                        type="button"
                        role="menuitem"
                        disabled={isCurrent || busyId !== null}
                        onClick={() => void login(it.identity_id, true)}
                        className={cx(
                          'flex w-full items-center justify-between gap-2 rounded-control border-0 px-3 py-2 text-left text-body',
                          isCurrent ? 'bg-accent-soft text-accent' : 'press cursor-pointer bg-transparent text-ink hover:bg-ink/[0.06]',
                        )}
                      >
                        <span className="min-w-0 truncate">{identityName(it)}</span>
                        {isCurrent ? <span className="shrink-0 text-caption">当前</span> : null}
                      </button>
                    );
                  })}
                </div>
              </>
            ) : null}
          </div>
          <Button variant="ghost" title={demo ? '退出，回到身份选择页' : '退出登录'} aria-label="退出" icon={<LogOut size={16} aria-hidden />} onClick={() => void logout()}>
            <span className="hidden sm:inline">退出</span>
          </Button>
        </header>

        {fallbackBanner ? (
          <div className="flex items-center gap-2 border-b border-warning/40 bg-warning-soft px-4 py-1 text-caption text-ink">
            <span className="min-w-0 flex-1 break-words">{health?.model?.reason === 'NO_KEY' ? '还没有配置模型密钥，现在按规则回答，数字不受影响。生产主管可在「系统健康」里点「模型设置」填写。' : '模型暂不可用，已切换为规则模式，数字不受影响。'}</span>
            <button type="button" aria-label="关闭提示" onClick={() => setBannerOff(true)} className="press flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-control border-0 bg-transparent hover:bg-ink/[0.06]">
              <X size={12} aria-hidden />
            </button>
          </div>
        ) : null}
        {down ? (
          <div className="border-b border-danger/30 bg-danger-soft px-4 py-1 text-caption text-ink">
            连不上本机服务。下一步：请确认服务已启动，页面会自动重新连接。
          </div>
        ) : null}

        <div className="flex min-h-0 min-w-0 flex-1">
          <aside className="sticky top-12 hidden h-[calc(100vh-48px)] w-60 shrink-0 overflow-y-auto md:block">{navBody}</aside>
          {drawer ? (
            <div className="fixed inset-0 z-50 md:hidden">
              <div className="absolute inset-0 bg-[rgba(18,28,44,.32)] animate-scrim" onClick={() => setDrawer(false)} aria-hidden />
              <aside className="mat-frost-pop absolute top-0 bottom-0 left-0 w-64 max-w-[80%] overflow-y-auto animate-drawer">
                <div className="flex h-12 items-center justify-between border-b border-ink/[0.07] px-4">
                  <span className="text-body font-semibold">生产报表</span>
                  <button type="button" aria-label="关闭导航" onClick={() => setDrawer(false)} className="press flex h-8 w-8 cursor-pointer items-center justify-center rounded-control border-0 bg-transparent hover:bg-ink/[0.06]">
                    <X size={16} aria-hidden />
                  </button>
                </div>
                {navBody}
              </aside>
            </div>
          ) : null}
          <main key={sessionKey} className="min-w-0 flex-1 p-4 md:p-6">
            <div className="mx-auto w-full max-w-6xl min-w-0">
              <div hidden={current !== 'workbench'}>
                <Workbench active={current === 'workbench'} />
              </div>
              {current === 'daily' ? <Daily /> : null}
              {current === 'preview' ? <ReportPreview /> : null}
              {current === 'published' ? <Published /> : null}
              {current === 'kb' ? <Policies /> : null}
              {current === 'oa' ? <OaRecords /> : null}
              {current === 'cleaning' ? <Cleaning /> : null}
              {current === 'audit' ? <Audit /> : null}
              {current === 'backup' ? <Backups /> : null}
              {current === 'health' ? <SystemHealth /> : null}
              {current === 'help' ? <Help /> : null}
            </div>
          </main>
        </div>
      </div>
      <Tour open={tourOpen} onClose={closeTour} />
      <PasswordDialog
        open={authMode === 'account' && (pwOpen || identity.must_change === true)}
        forced={identity.must_change === true}
        onClose={() => setPwOpen(false)}
        onDone={() => {
          setPwOpen(false);
          setIdentity({ ...identity, must_change: false });
          setSessionKey((k) => k + 1);
          toast('口令已修改，其他设备上的登录已失效。');
        }}
      />
      {toastLayer}
    </AppContext.Provider>
  );
}
