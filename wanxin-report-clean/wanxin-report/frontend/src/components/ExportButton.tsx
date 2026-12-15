// 导出与下载按钮：向后端要一个文件并交给浏览器保存。导出什么、谁能导出都由后端按页面同样的权限决定。
import { useState } from 'react';
import { Download } from 'lucide-react';
import { downloadFile } from '../api';
import { useApp } from '../app-context';
import { Button, toApiError } from '../ui';

type Query = Record<string, string | number | boolean | null | undefined>;

export function ExportButton(props: {
  path: string;
  query?: Query;
  filename: string;
  label?: string;
  done?: string;
  size?: 'sm';
  disabled?: boolean;
}) {
  const { path, query, filename, label = '导出 Excel', done = '已导出，导出动作已记入审计', size, disabled } = props;
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      await downloadFile(path, query, filename);
      toast(done, 'success');
    } catch (e) {
      const err = toApiError(e);
      toast(`${err.message}${err.nextStep ? ' ' + err.nextStep : ''}`, 'danger');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button size={size} icon={<Download size={size === 'sm' ? 12 : 16} aria-hidden />} loading={busy} disabled={disabled} onClick={run}>
      {label}
    </Button>
  );
}

export default ExportButton;
