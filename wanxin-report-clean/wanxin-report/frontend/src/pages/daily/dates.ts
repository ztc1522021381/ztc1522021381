/** 数据起始日与统计截止日。截止日默认按契约固定；服务端延后截止日后，应用启动时用健康接口的值同步一次。 */
export const DATA_START = '2026-06-01';
export let CUTOFF = '2026-12-06';

export function setCutoff(value?: string | null): void {
  if (value && /^\d{4}-\d{2}-\d{2}$/.test(value)) CUTOFF = value;
}

/** 截止日往前数 n 天（YYYY-MM-DD） */
export function daysBeforeCutoff(n: number): string {
  const d = new Date(`${CUTOFF}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - n);
  return d.toISOString().slice(0, 10);
}
