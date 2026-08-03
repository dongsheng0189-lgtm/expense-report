import { test } from 'node:test';
import assert from 'node:assert';
import {
  isSessionExpired, reportIfSessionExpired, __resetForTests,
} from '../../app/static/js/session_guard.js';

test('isSessionExpired：401 + session_expired / not_logged_in 為 true', () => {
  assert.equal(isSessionExpired(401, { status: 'session_expired' }), true);
  assert.equal(isSessionExpired(401, { status: 'not_logged_in' }), true);
});

test('isSessionExpired：401 + role_required 的 {error:"unauthenticated"} 也為 true', () => {
  // session 被清空後，之後每個請求走 @role_required → 回 {error:"unauthenticated"}
  // （用 error 鍵、無 status）。guard 必須認得這種形狀，否則 PWA 還原/切頁時
  // 卡在「讀不到資料」而不被踢回計算機。
  assert.equal(isSessionExpired(401, { error: 'unauthenticated' }), true);
});

test('isSessionExpired：其他情況為 false', () => {
  assert.equal(isSessionExpired(401, { status: 'reauth_required' }), false);
  assert.equal(isSessionExpired(401, { status: 'location_blocked' }), false);
  assert.equal(isSessionExpired(200, { status: 'ok' }), false);
  assert.equal(isSessionExpired(401, null), false);
  assert.equal(isSessionExpired(401, undefined), false);
  // forbidden（角色不符）是 403、不是 session 過期，不該踢回計算機
  assert.equal(isSessionExpired(403, { error: 'forbidden' }), false);
});

test('reportIfSessionExpired：命中時導回 /，且冪等（第二次不重複導）', () => {
  __resetForTests();
  const w = { location: { href: '/audit' } };
  globalThis.window = w;
  reportIfSessionExpired(401, { status: 'session_expired' });
  assert.equal(w.location.href, '/');
  // 已踢出後，換新的 location 再呼叫也不再導向
  const w2 = { location: { href: '/reports' } };
  globalThis.window = w2;
  reportIfSessionExpired(401, { status: 'not_logged_in' });
  assert.equal(w2.location.href, '/reports');
  delete globalThis.window;
});

test('reportIfSessionExpired：非命中不導向', () => {
  __resetForTests();
  const w = { location: { href: '/audit' } };
  globalThis.window = w;
  reportIfSessionExpired(200, { status: 'ok' });
  reportIfSessionExpired(401, { status: 'reauth_required' });
  assert.equal(w.location.href, '/audit');
  delete globalThis.window;
});
