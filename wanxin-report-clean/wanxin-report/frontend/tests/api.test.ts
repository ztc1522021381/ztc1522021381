// 接口层纯函数单测（仅用 Node 内置测试能力）
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, api, buildQuery, identityName, itemsOf, request, unwrap } from '../src/api.ts';

test('buildQuery 跳过空值并做编码', () => {
  assert.equal(buildQuery(undefined), '');
  assert.equal(buildQuery({ a: '', b: null, c: undefined }), '');
  assert.equal(buildQuery({ type: 'weekly', period: '2026-11-30', scope: 'ALL' }), '?type=weekly&period=2026-11-30&scope=ALL');
  assert.equal(buildQuery({ q: 'A 线', page: 1 }), '?q=A%20%E7%BA%BF&page=1');
});

test('itemsOf 兼容数组与常见包裹键', () => {
  assert.deepEqual(itemsOf([1, 2]), [1, 2]);
  assert.deepEqual(itemsOf({ items: [1] }), [1]);
  assert.deepEqual(itemsOf({ routes: ['r'] }), ['r']);
  assert.deepEqual(itemsOf(null), []);
  assert.deepEqual(itemsOf({ other: 1 }), []);
});

test('unwrap 取出被包了一层的对象', () => {
  assert.deepEqual(unwrap({ report: { report_id: 'WX-A-20261202' }, oa_records: [] }, 'report'), {
    report: { report_id: 'WX-A-20261202' },
    oa_records: [],
    report_id: 'WX-A-20261202',
  });
  assert.deepEqual(unwrap({ report_id: 'WX-A-20261202' }, 'report'), { report_id: 'WX-A-20261202' });
});

test('identityName 优先用接口显示名，否则用内置中文名', () => {
  assert.equal(identityName({ identity_id: 'line_a', role: 'filler', line_id: 'A' }), 'A 线填报员');
  assert.equal(identityName({ identity_id: 'manager', role: 'manager', line_id: null, display_name: '管理人员' }), '管理人员');
  assert.equal(identityName(null), '');
});

test('审计导出地址带筛选条件', () => {
  assert.equal(api.auditExportUrl({ result: 'denied' }), '/api/audit/export?result=denied');
});

test('request 把信封错误转成带下一步的 ApiError', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (async () =>
    new Response(
      JSON.stringify({
        ok: false,
        data: null,
        error: { code: 'FORBIDDEN_LINE', message: '当前身份是 A 线填报员，不能查看或处理 B 线日报。', next_step: '请切换到有权限的身份后重试。', details: {} },
        request_id: 'req_1',
        trace_id: 'tr_1',
        server_time: '2026-12-06T09:30:00+08:00',
      }),
      { status: 403, headers: { 'content-type': 'application/json' } },
    )) as typeof fetch;
  try {
    await assert.rejects(request('GET', '/daily', { query: { line: 'B' } }), (e: unknown) => {
      assert.ok(e instanceof ApiError);
      assert.equal(e.code, 'FORBIDDEN_LINE');
      assert.equal(e.nextStep, '请切换到有权限的身份后重试。');
      assert.equal(e.status, 403);
      assert.equal(e.traceId, 'tr_1');
      return true;
    });
  } finally {
    globalThis.fetch = original;
  }
});

test('request 在连不上服务时给出白话提示', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (async () => {
    throw new TypeError('failed');
  }) as typeof fetch;
  try {
    await assert.rejects(request('GET', '/health'), (e: unknown) => {
      assert.ok(e instanceof ApiError);
      assert.equal(e.code, 'NETWORK');
      assert.ok(e.nextStep.length > 0);
      return true;
    });
  } finally {
    globalThis.fetch = original;
  }
});

test('request 成功时只返回信封里的 data', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ ok: true, data: { status: 'ok' }, error: null, request_id: 'r', trace_id: 't', server_time: '2026-12-06T09:30:00+08:00' }), {
      status: 200,
    })) as typeof fetch;
  try {
    assert.deepEqual(await request('GET', '/health'), { status: 'ok' });
  } finally {
    globalThis.fetch = original;
  }
});
