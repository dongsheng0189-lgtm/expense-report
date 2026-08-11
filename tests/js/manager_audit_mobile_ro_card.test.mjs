import { test } from 'node:test';
import assert from 'node:assert/strict';
import { roCardHtml } from '../../app/static/js/manager_audit_mobile.js';

// Bug：會計退單→待稽核看得到歷程，主管打勾後跑到總表查詢卻看不到（roCardHtml 漏了歷程按鈕，
// 桌面版 admin_audit.js 與手機版 cardHtml 都有）。這支鎖住 roCardHtml 的 markup 契約。

test('roCardHtml：has_audit_log 為真時產出歷程按鈕與展開容器', () => {
  const html = roCardHtml({ id: 42, amount: 100, status: 'reconciled', has_audit_log: true });
  assert.match(html, /class="mb-au-hist-toggle"/);
  assert.match(html, /data-act="hist"/);
  assert.match(html, /class="mb-au-hist" hidden/);
});

test('roCardHtml：has_audit_log 為假時不產出歷程按鈕', () => {
  const html = roCardHtml({ id: 42, amount: 100, status: 'reconciled', has_audit_log: false });
  assert.doesNotMatch(html, /mb-au-hist-toggle/);
});

test('roCardHtml：卡片帶 data-id，供展開歷程時查 expense id', () => {
  const html = roCardHtml({ id: 42, amount: 100, status: 'reconciled', has_audit_log: true });
  assert.match(html, /<article class="mb-ro-card" data-id="42">/);
});
