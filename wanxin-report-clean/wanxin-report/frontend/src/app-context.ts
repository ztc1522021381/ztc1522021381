import { createContext, useContext } from 'react';
import type { Health, Identity, Role } from './api';

export type PageKey =
  | 'workbench'
  | 'daily'
  | 'preview'
  | 'published'
  | 'kb'
  | 'oa'
  | 'cleaning'
  | 'audit'
  | 'backup'
  | 'health'
  | 'help';

export interface AppCtx {
  /** 当前登录身份（只来自会话） */
  identity: Identity;
  role: Role;
  /** 当前身份显示名，如「A 线填报员」 */
  displayName: string;
  /** 顶栏健康状态；null 表示还没取到 */
  health: Health | null;
  refreshHealth: () => void;
  /** 当前页与页面参数（如 { report_no: 'RPT-…' }） */
  page: PageKey;
  params: Record<string, string>;
  /** 跳到某页；无权页会被忽略 */
  go: (page: PageKey, params?: Record<string, string>) => void;
  /** 右上角轻提示 */
  toast: (text: string, tone?: 'success' | 'info' | 'warning' | 'danger') => void;
  /** 会话整体失效（如恢复备份后）：回登录页并显示说明 */
  endSession: (message: string) => void;
  /** 重新打开 3 步导览 */
  openTour: () => void;
}

export const AppContext = createContext<AppCtx | null>(null);

export function useApp(): AppCtx {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('页面未处于登录后的应用上下文中');
  return ctx;
}
