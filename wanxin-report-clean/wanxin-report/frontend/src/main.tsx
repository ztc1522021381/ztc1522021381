import { Component, StrictMode } from 'react';
import type { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './index.css';

/** 页面级兜底：渲染出错时给出白话说明与下一步，不白屏 */
class PageGuard extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  render() {
    if (!this.state.broken) return this.props.children;
    return (
      <div className="mx-auto mt-8 max-w-md mat-glass rounded-card p-6">
        <h1 className="m-0 text-page-title font-semibold">页面显示出了问题</h1>
        <p className="mt-2 mb-4 text-body text-ink-2">这一页的内容没能正常显示，你的数据没有受影响。下一步：点下面的按钮重新打开页面。</p>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="h-8 cursor-pointer rounded-control border border-accent bg-accent px-3 text-body text-white hover:bg-accent-hover"
        >
          重新打开页面
        </button>
      </div>
    );
  }
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <PageGuard>
      <App />
    </PageGuard>
  </StrictMode>,
);
