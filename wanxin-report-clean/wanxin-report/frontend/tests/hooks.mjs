// 单测用的模块钩子：让 Node 直接加载 src 下的 TS 源码
// - 解析：相对路径无后缀时依次尝试 .ts、/index.ts
// - 加载：把源码中的 import.meta.env 替换为 ({})（仅构建工具注入，Node 下不存在）
import { existsSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const EXTS = ['.ts', '/index.ts'];

function isFile(url) {
  try {
    return statSync(fileURLToPath(url)).isFile();
  } catch {
    return false;
  }
}

export async function resolve(specifier, context, nextResolve) {
  const relative = specifier.startsWith('./') || specifier.startsWith('../');
  if (relative && context.parentURL) {
    const base = new URL(specifier, context.parentURL);
    if (!isFile(base.href)) {
      for (const ext of EXTS) {
        const candidate = new URL(specifier.replace(/\/$/, '') + ext, context.parentURL);
        if (existsSync(fileURLToPath(candidate)) && isFile(candidate.href)) {
          return nextResolve(candidate.href, context);
        }
      }
    }
  }
  return nextResolve(specifier, context);
}

export async function load(url, context, nextLoad) {
  const result = await nextLoad(url, context);
  if (url.endsWith('.ts') && !url.includes('/node_modules/') && result.source != null) {
    const text = typeof result.source === 'string' ? result.source : Buffer.from(result.source).toString('utf8');
    if (text.includes('import.meta.env')) {
      return { ...result, source: text.replaceAll('import.meta.env', '({})') };
    }
  }
  return result;
}
