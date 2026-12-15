// 注册单测模块钩子（仅使用 Node 内置能力）
import { register } from 'node:module';

register('./hooks.mjs', import.meta.url);
