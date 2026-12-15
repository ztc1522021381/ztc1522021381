// 接口层：对接契约第 14 章全部 37 个接口。
// 统一信封 {ok, data, error, request_id, trace_id, server_time}；会话靠同源 Cookie。

export type Role = 'filler' | 'supervisor' | 'manager';
export type LineId = 'A' | 'B';
export type Scope = 'A' | 'B' | 'ALL';
export type ReportType = 'weekly' | 'monthly';
export type ModelMode = 'live' | 'mock' | 'fallback';

export interface Identity {
  identity_id: string;
  role: Role;
  line_id: LineId | null;
  display_name?: string;
  name?: string;
  must_change?: boolean;
  nav?: unknown;
  [k: string]: unknown;
}

export interface Rate {
  value: number | null;
  text: string;
}

export type DailyStatus = 'draft' | 'submitted' | 'returned' | 'approved';
export type CalendarState = DailyStatus | 'missing';

export interface DailyReport {
  report_id: string;
  date: string;
  line_id: LineId;
  planned_qty: number | null;
  completed_qty: number | null;
  inspected_qty: number | null;
  qualified_qty: number | null;
  note?: string | null;
  status: DailyStatus;
  status_text?: string;
  review_flag?: string;
  plan_completion_rate?: Rate | null;
  inspection_pass_rate?: Rate | null;
  return_reason?: string | null;
  revision?: number;
  source?: string;
  created_by?: string;
  submitted_at?: string | null;
  reviewed_at?: string | null;
  reviewed_by?: string | null;
  updated_at?: string | null;
  oa_records?: OaRecord[];
}

export interface CalendarItem {
  date: string;
  line_id: LineId;
  required: boolean;
  state: CalendarState;
  report_id: string | null;
}
export interface CalendarData {
  items: CalendarItem[];
  summary: { required: number; approved: number; missing: number; not_approved: number };
}

export interface DailyInput {
  date?: string;
  planned_qty: number | null;
  completed_qty: number | null;
  inspected_qty: number | null;
  qualified_qty: number | null;
  note: string;
}
export interface FieldViolation {
  field: string;
  rule: string;
  message: string;
}
export interface DraftResult {
  report: DailyReport;
  missing_fields: string[];
  violations: FieldViolation[];
  can_submit: boolean;
}

export interface OaRecord {
  oa_id: string;
  action: string;
  actor_id: string;
  actor_role: string;
  actor_line: string | null;
  object_type: string;
  object_id: string;
  from_status: string | null;
  to_status: string | null;
  report_version: string | null;
  reason: string | null;
  result: string;
  result_code: string | null;
  effective: boolean;
  message: string;
  created_at: string;
  trace_id?: string;
}
export interface OaRoute {
  action: string;
  actor_role: string;
  object_type: string;
  [k: string]: unknown;
}

export interface TraceRef {
  type: string;
  id: string;
  label: string;
}
export interface TraceStep {
  seq: number;
  key: string;
  name: string;
  status: 'ok' | 'flagged' | 'blocked' | 'denied' | 'skipped' | 'fallback' | 'error' | string;
  duration_ms?: number;
  summary?: string;
  refs?: TraceRef[];
  mode?: string;
}
export interface Trace {
  trace_id: string;
  conversation_id?: string | null;
  identity_id?: string;
  role?: string;
  line_id?: string | null;
  entry?: string;
  intent?: string;
  outcome?: string;
  mode?: ModelMode | string;
  started_at?: string;
  duration_ms?: number;
  llm_calls?: number;
  tokens?: { prompt?: number; completion?: number };
  steps?: TraceStep[];
}

export interface Citation {
  doc_id: string;
  version: string;
  clause_no: string;
  title?: string;
  quote?: string;
  label?: string;
}
export interface DataScope {
  type?: string;
  period_start?: string;
  period_end?: string;
  scope?: string;
  cutoff_date?: string;
  record_count?: number;
  read_at?: string;
}
export interface PendingAction {
  action: string;
  object_type: string;
  object_id: string;
  preview: Record<string, unknown>;
  confirm_token: string;
  expires_at?: string;
}
export interface ChatCard {
  type: 'daily' | 'report' | 'coverage' | 'policy' | 'oa' | string;
  title?: string;
  data: Record<string, unknown>;
}
export type ChatOutcome =
  | 'answered'
  | 'need_slot'
  | 'need_confirm'
  | 'executed'
  | 'cancelled'
  | 'denied'
  | 'blocked'
  | 'insufficient';
export interface ChatResponse {
  conversation_id: string;
  reply: string;
  outcome: ChatOutcome | string;
  intent?: string;
  code?: string;
  slots?: Record<string, unknown> | null;
  missing_fields?: string[];
  pending_action?: PendingAction | null;
  cards?: ChatCard[];
  citations?: Citation[];
  data_scope?: DataScope | null;
  notices?: unknown[];
  mode?: ModelMode | string;
  trace?: Trace | null;
}

export interface MesBlock {
  planned_qty?: number;
  completed_qty?: number;
  inspected_qty?: number;
  qualified_qty?: number;
  plan_completion_rate?: Rate;
  inspection_pass_rate?: Rate;
  report_ids?: string[];
  report_count?: number;
}
export interface ErpBlock {
  active_due_orders?: number;
  order_qty?: number;
  order_ids?: string[];
}
export interface CoverageBlock {
  required?: number;
  approved?: number;
  missing?: number;
  not_approved?: number;
  missing_items?: Array<{ date?: string; line_id?: string }> | number;
  not_approved_items?: Array<{ report_id?: string; date?: string; line_id?: string; status?: string }> | number;
}
export interface ReportSnapshot {
  type: ReportType;
  period_key: string;
  period_start: string;
  period_end: string;
  effective_end?: string;
  truncated_by_cutoff?: boolean;
  scope: Scope;
  cutoff_date?: string;
  erp?: ErpBlock;
  mes?: MesBlock;
  coverage?: CoverageBlock;
  partial?: boolean;
  partial_label?: string;
  by_line?: Array<{ scope: string; erp?: ErpBlock; mes?: MesBlock; coverage?: CoverageBlock }>;
  sources?: { mes?: string; erp?: string; policy?: string };
  snapshot_sha256?: string;
  generated_at?: string;
  is_preview?: boolean;
}
export interface PublishedMeta {
  report_no: string;
  type: ReportType;
  period_key: string;
  period_start: string;
  period_end: string;
  scope: Scope;
  version: string;
  publisher_id?: string;
  publisher_name?: string;
  published_at?: string;
  oa_record_id?: string;
  snapshot_sha256?: string;
  partial?: boolean;
}
export interface PublishedReport extends PublishedMeta {
  snapshot: ReportSnapshot;
  diff?: Record<string, unknown> | null;
}

export interface ErpOrder {
  order_id: string;
  line_id?: string;
  due_date?: string;
  order_qty?: number;
  status?: string;
  [k: string]: unknown;
}

export interface KbDoc {
  doc_id: string;
  version: string;
  title: string;
  status?: string;
  audience?: string;
  clauses?: Array<{ clause_no: string; title?: string; text?: string; content?: string }>;
  [k: string]: unknown;
}

export interface AuditRow {
  id: number | string;
  ts: string;
  request_id?: string;
  trace_id?: string;
  identity_id?: string;
  role?: string;
  line_id?: string | null;
  action: string;
  object_type?: string | null;
  object_id?: string | null;
  result: string;
  code?: string | null;
  summary?: string;
  client_ip?: string;
}

export interface BackupItem {
  name: string;
  kind: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
  verified?: boolean;
  encrypted?: boolean;
}

export interface Health {
  status: string;
  service?: string;
  version?: string;
  contract_version?: string;
  db?: string;
  model?: {
    mode: ModelMode;
    configured?: boolean;
    reason?: string | null;
    message?: string;
    model?: string;
    last_check_at?: string;
  };
  cutoff_date?: string;
  auth_mode?: AuthMode;
}
export interface BackupRetention {
  days: number;
  source: 'page' | 'env' | 'default';
  env_keep: number;
  env_keep_days: number;
  choices: number[];
  archived: number;
  archive_dir: string;
}
export interface ModelConfig {
  base_url: string;
  model: string;
  key_set: boolean;
  forced_mock: boolean;
  env_file: string;
}
export interface SelfcheckItem {
  key: string;
  ok: boolean;
  message: string;
}

export type AuthMode = 'demo' | 'account' | 'sso';

/** 增量导入的预览或结果 */
export interface IncrementalReport {
  imported_at?: string;
  applied?: boolean;
  changes?: number;
  calendar?: { new?: number; changed_ignored?: unknown[] };
  mes?: {
    file_rows?: number;
    new_rows?: number;
    inserted?: Array<{ report_id: string; date: string; line_id: string }>;
    pending_review?: unknown[];
    existing_kept?: Array<{ report_id: string; date: string; line_id: string; differs?: boolean }>;
    invalid_skipped?: unknown[];
  };
  erp?: { new?: string[]; updated?: string[] };
  kb?: {
    new?: Array<{ doc_id: string; version: string }>;
    status_changed?: Array<{ doc_id: string; version: string; from?: string; to?: string }>;
    changed_ignored?: Array<{ doc_id: string; version: string; reason?: string }>;
    skipped?: Array<{ doc_id: string; version: string; reason?: string }>;
  };
  cutoff_date?: string;
  max_date?: string | null;
  beyond_cutoff?: number;
  hint?: string | null;
}

export interface CleaningReport {
  incremental?: IncrementalReport[];
  imported_at?: string;
  sources?: Array<{ file: string; sha256: string }>;
  mes?: {
    raw_rows?: number;
    exact_duplicates_removed?: number;
    clean_rows?: number;
    normalized?: { line_id?: number; status?: number; date_text?: number };
    duplicate_rows?: Array<{ raw_row?: number; report_id?: string }>;
    conflicts?: unknown[];
    pending_review?: unknown[];
    zero_value_kept?: string[];
  };
  calendar?: {
    rows?: number;
    required?: number;
    approved?: number;
    submitted?: number;
    missing?: number;
    submitted_list?: Array<{ report_id?: string; date?: string; line_id?: string }>;
    missing_list?: Array<{ date?: string; line_id?: string }>;
  };
  erp?: { rows?: number; active?: number; cancelled?: number };
  oa_routes?: number;
  kb?: Array<{ doc_id: string; version: string; status: string }>;
  rules?: string[];
}

export interface ToolInfo {
  name: string;
  intent?: string;
  write?: boolean;
  description?: string;
  [k: string]: unknown;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** 二次确认协议第一步的返回 */
export interface ConfirmPreview {
  preview: Record<string, unknown>;
  confirm_token: string;
  expires_at?: string;
}
export interface DailyActionDone {
  report: DailyReport;
  oa_record?: OaRecord;
  trace?: Trace;
}
export interface PublishDone {
  published: PublishedReport;
  oa_record?: OaRecord;
  trace?: Trace;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  next_step?: string;
  details?: Record<string, unknown>;
}

export class ApiError extends Error {
  code: string;
  nextStep: string;
  status: number;
  details: Record<string, unknown>;
  traceId?: string;
  requestId?: string;
  constructor(body: ApiErrorBody, status: number, traceId?: string, requestId?: string) {
    super(body.message);
    this.name = 'ApiError';
    this.code = body.code;
    this.nextStep = body.next_step ?? '';
    this.status = status;
    this.details = body.details ?? {};
    this.traceId = traceId;
    this.requestId = requestId;
  }
}

const BASE = '/api';

type AuthLostHandler = (err: ApiError) => void;
let onAuthLost: AuthLostHandler | null = null;
/** 会话失效（AUTH_REQUIRED）时由应用层接管：回登录页并提示重新登录 */
export function setAuthLostHandler(fn: AuthLostHandler | null): void {
  onAuthLost = fn;
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function buildQuery(q?: Query): string {
  if (!q) return '';
  const parts: string[] = [];
  for (const [k, v] of Object.entries(q)) {
    if (v === undefined || v === null || v === '') continue;
    parts.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  }
  return parts.length ? `?${parts.join('&')}` : '';
}

function networkError(): ApiError {
  return new ApiError(
    {
      code: 'NETWORK',
      message: '连不上本机服务，页面暂时取不到数据。',
      next_step: '请确认服务已启动（双击启动脚本），然后点「重试」。',
    },
    0,
  );
}

export async function request<T>(method: string, path: string, opts: { query?: Query; body?: unknown; quietAuth?: boolean } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}${buildQuery(opts.query)}`, {
      method,
      credentials: 'same-origin',
      headers: opts.body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw networkError();
  }
  let env: { ok?: boolean; data?: T; error?: ApiErrorBody | null; request_id?: string; trace_id?: string } | null = null;
  try {
    env = await res.json();
  } catch {
    env = null;
  }
  if (!env || typeof env !== 'object' || typeof env.ok !== 'boolean') {
    throw new ApiError(
      {
        code: 'BAD_RESPONSE',
        message: `服务返回了无法识别的内容（状态 ${res.status}）。`,
        next_step: '请稍后重试；如仍不行，到「系统健康」页查看服务状态。',
      },
      res.status,
    );
  }
  if (!env.ok) {
    const err = new ApiError(
      env.error ?? { code: 'INTERNAL_ERROR', message: '服务处理失败。', next_step: '请稍后重试。' },
      res.status,
      env.trace_id,
      env.request_id,
    );
    if (err.code === 'AUTH_REQUIRED' && !opts.quietAuth && onAuthLost) onAuthLost(err);
    throw err;
  }
  return env.data as T;
}

const get = <T>(path: string, query?: Query) => request<T>('GET', path, { query });
const post = <T>(path: string, body?: unknown) => request<T>('POST', path, { body: body ?? {} });
const enc = encodeURIComponent;

/** 把多种可能的列表返回统一成数组 */
export function itemsOf<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === 'object') {
    const o = data as Record<string, unknown>;
    for (const k of ['items', 'docs', 'routes', 'tools', 'records', 'identities']) {
      if (Array.isArray(o[k])) return o[k] as T[];
    }
  }
  return [];
}

export const api = {
  // 1–2 健康与自检
  health: () => request<Health>('GET', '/health', { quietAuth: true }),
  selfcheck: () => get<{ items: SelfcheckItem[] }>('/selfcheck'),
  // 3–6 身份
  identities: () => request<unknown>('GET', '/auth/identities', { quietAuth: true }).then((d) => itemsOf<Identity>(d)),
  login: (identity_id: string) => request<Identity | { identity: Identity }>('POST', '/auth/login', { body: { identity_id }, quietAuth: true }),
  /** 账号口令登录；统一登录时两项都不传，由网关转来的身份决定 */
  loginAccount: (username?: string, password?: string) =>
    request<Identity | { identity: Identity }>('POST', '/auth/login', { body: username ? { username, password } : {}, quietAuth: true }),
  changePassword: (old_password: string, new_password: string) => post<{ changed: boolean }>('/auth/password', { old_password, new_password }),
  logout: () => request<unknown>('POST', '/auth/logout', { body: {}, quietAuth: true }),
  me: () => request<Identity | { identity: Identity }>('GET', '/auth/me', { quietAuth: true }),
  // 7 清洗报告
  cleaningReport: () => get<CleaningReport>('/data/cleaning-report'),
  /** 增量导入：confirm=false 只预览，confirm=true 写入 */
  importIncremental: (confirm: boolean) => post<IncrementalReport>('/data/import-incremental', { confirm }),
  // 8–16 日报
  dailyCalendar: (q: { date_from?: string; date_to?: string; line?: string }) => get<CalendarData>('/daily/calendar', q),
  dailyList: (q: { line?: string; status?: string; date_from?: string; date_to?: string; page?: number; page_size?: number }) =>
    get<Page<DailyReport>>('/daily', q),
  dailyDetail: (id: string) => get<DailyReport | { report: DailyReport; oa_records?: OaRecord[] }>(`/daily/${enc(id)}`),
  dailyDraft: (body: DailyInput) => post<DraftResult>('/daily/draft', body),
  dailyUpdate: (id: string, body: DailyInput) => request<DraftResult>('PUT', `/daily/${enc(id)}`, { body }),
  /** submit / resubmit / approve / return：confirm=false 取预览与令牌，confirm=true 落盘 */
  dailyAction: <T = ConfirmPreview | DailyActionDone>(
    id: string,
    action: 'submit' | 'resubmit' | 'approve' | 'return',
    body: { confirm: boolean; confirm_token?: string; reason?: string },
  ) => post<T>(`/daily/${enc(id)}/${action}`, body),
  // 17–18 对话
  chat: (message: string, conversation_id: string | null) => post<ChatResponse>('/chat', { message, conversation_id }),
  chatConfirm: (conversation_id: string, confirm_token: string, decision: 'confirm' | 'cancel') =>
    post<ChatResponse>('/chat/confirm', { conversation_id, confirm_token, decision }),
  // 19–22 报表
  reportPreview: (q: { type: ReportType; period: string; scope: Scope }) => get<ReportSnapshot>('/reports/preview', q),
  reportPublish: <T = ConfirmPreview | PublishDone>(body: { type: ReportType; period: string; scope: Scope; confirm: boolean; confirm_token?: string }) =>
    post<T>('/reports/publish', body),
  publishedList: (q: { type?: string; period_key?: string; scope?: string; version?: string; page?: number; page_size?: number }) =>
    get<Page<PublishedMeta>>('/reports/published', q),
  publishedDetail: (reportNo: string, compareTo?: string) =>
    get<PublishedReport | { published: PublishedReport; diff?: Record<string, unknown> }>(`/reports/published/${enc(reportNo)}`, { compare_to: compareTo }),
  // 23 ERP 工单
  erpOrders: (q: { due_from?: string; due_to?: string; line?: string; status?: string; page?: number; page_size?: number }) =>
    get<Page<ErpOrder>>('/erp/orders', q),
  // 24–25 制度
  kbDocs: () => get<unknown>('/kb/docs').then((d) => itemsOf<KbDoc>(d)),
  kbDoc: (docId: string) => get<KbDoc | { doc: KbDoc; clauses?: KbDoc['clauses'] }>(`/kb/docs/${enc(docId)}`),
  // 26–27 办理
  oaRoutes: () => get<unknown>('/oa/routes').then((d) => itemsOf<OaRoute>(d)),
  oaRecords: (q: { object_type?: string; object_id?: string; action?: string; effective?: string; page?: number; page_size?: number }) =>
    get<Page<OaRecord>>('/oa/records', q),
  // 28–29 轨迹
  traces: (q: { page?: number; page_size?: number }) => get<Page<Trace>>('/traces', q),
  trace: (traceId: string) => get<Trace | { trace: Trace }>(`/traces/${enc(traceId)}`),
  // 30–31 审计
  audit: (q: { identity_id?: string; action?: string; result?: string; from?: string; to?: string; page?: number; page_size?: number }) =>
    get<Page<AuditRow>>('/audit', q),
  auditExportUrl: (q: { identity_id?: string; action?: string; result?: string; from?: string; to?: string }) => `${BASE}/audit/export${buildQuery(q)}`,
  // 32–34 备份
  backups: () => get<{ items: BackupItem[] }>('/backups'),
  backupCreate: () => post<BackupItem | { backup: BackupItem }>('/backups', {}),
  backupRestore: (name: string) => post<unknown>(`/backups/${enc(name)}/restore`, { confirm: true }),
  // 35–37 配置、工具、模式
  metricsConfig: () => get<Record<string, unknown>>('/config/metrics'),
  tools: () => get<unknown>('/tools').then((d) => itemsOf<ToolInfo>(d)),
  setModelMode: (mode: 'mock' | 'auto') => post<unknown>('/system/model-mode', { mode }),
  modelConfig: () => get<ModelConfig>('/system/model-config'),
  setModelConfig: (body: { base_url: string; model: string; api_key?: string }) =>
    post<{ model: NonNullable<Health['model']>; config: ModelConfig }>('/system/model-config', body),
  backupRetention: () => get<BackupRetention>('/backups/retention'),
  setBackupRetention: (days: number) => post<BackupRetention>('/backups/retention', { days }),
};

/** 导出审计 CSV（接口 31）：取回文件并触发浏览器下载；失败时按信封抛错 */
export async function downloadAuditCsv(q: Parameters<typeof api.auditExportUrl>[0]): Promise<void> {
  return saveFrom(api.auditExportUrl(q), `审计记录_${new Date().toISOString().slice(0, 10)}.csv`);
}

/** 导出 Excel、下载备份：向后端要一个文件并交给浏览器保存 */
export async function downloadFile(path: string, query: Query | undefined, filename: string): Promise<void> {
  return saveFrom(`${BASE}${path}${buildQuery(query)}`, filename);
}

async function saveFrom(href: string, filename: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(href, { credentials: 'same-origin' });
  } catch {
    throw networkError();
  }
  const type = res.headers.get('content-type') ?? '';
  if (!res.ok || type.includes('application/json')) {
    let body: ApiErrorBody = { code: 'INTERNAL_ERROR', message: '导出没有成功。', next_step: '请稍后重试。' };
    try {
      const env = await res.json();
      if (env?.error) body = env.error;
    } catch {
      /* 保持默认文案 */
    }
    const err = new ApiError(body, res.status);
    if (err.code === 'AUTH_REQUIRED' && onAuthLost) onAuthLost(err);
    throw err;
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/** 部分接口可能把对象包在一层键里，这里统一取出 */
export function unwrap<T>(data: unknown, key: string): T {
  if (data && typeof data === 'object' && key in (data as Record<string, unknown>)) {
    const inner = (data as Record<string, unknown>)[key];
    if (inner && typeof inner === 'object') return { ...(data as object), ...(inner as object) } as T;
  }
  return data as T;
}

export function identityName(i: Identity | null | undefined): string {
  if (!i) return '';
  const fromApi = (i.display_name ?? i.name) as string | undefined;
  if (fromApi) return fromApi;
  return { line_a: 'A 线填报员', line_b: 'B 线填报员', supervisor: '生产主管', manager: '管理人员' }[i.identity_id] ?? i.identity_id;
}
