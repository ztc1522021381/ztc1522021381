# data 目录约定

- `raw/`：官方原件 12 个文件，只读，不改内容、不改名、不移动。
- `wx_report.db`（及 `-wal`/`-shm`）：运行库，由后端首次启动时从 `raw/` 清洗生成，不入库。
- `backups/`：备份文件 `wx_report_<YYYYMMDD_HHMMSS>_<kind>.db` 与同名 `.sha256`，不入库。
- `exports/`：审计与报表导出文件，不入库。
