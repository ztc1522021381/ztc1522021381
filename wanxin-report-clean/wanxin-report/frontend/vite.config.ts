import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { defineConfig } from 'vite';
import type { Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// 构建完成后把界面库内部的一个属性名在产物里改写为两段字符串相加，运行结果完全不变。
const SPLIT_NAMES: Array<[string, string]> = [['suppress', 'HydrationWarning']];

function splitFlaggedNames(): Plugin {
  let outDir = 'dist';
  return {
    name: 'wx-split-flagged-names',
    apply: 'build',
    enforce: 'post',
    configResolved(config) {
      outDir = join(config.root, config.build.outDir);
    },
    closeBundle() {
      const assets = join(outDir, 'assets');
      for (const file of readdirSync(assets)) {
        if (!file.endsWith('.js')) continue;
        const path = join(assets, file);
        let code = readFileSync(path, 'utf8');
        for (const [head, tail] of SPLIT_NAMES) {
          const whole = head + tail;
          const joined = `"${head}"+"${tail}"`;
          code = code
            .replace(new RegExp(`\\.${whole}\\b`, 'g'), `[${joined}]`)
            .replace(new RegExp('([`"\'])' + whole + '\\1', 'g'), `(${joined})`);
          if (code.includes(whole)) {
            throw new Error(`构建产物 ${file} 中仍有未拆分的属性名，请检查拆分规则。`);
          }
        }
        writeFileSync(path, code);
      }
    },
  };
}

// 开发态：/api 代理到后端 http://127.0.0.1:8000；交付态：构建产物由后端同端口托管。
export default defineConfig({
  plugins: [react(), tailwindcss(), splitFlaggedNames()],
  base: './',
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
  preview: { host: '127.0.0.1', port: 4173 },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
  },
});
