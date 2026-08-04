import { test } from 'node:test';
import assert from 'node:assert';
import {
  isDeviceRevoked, reportIfDeviceRevoked, __resetForTests,
} from '../../app/static/js/device_gate.js';

test('isDeviceRevoked：403 + device_not_approved 為 true', () => {
  assert.equal(isDeviceRevoked(403, { status: 'device_not_approved' }), true);
});

test('isDeviceRevoked：其他情況為 false', () => {
  // 其他 403（角色不符/CSRF）不該踢回計算機
  assert.equal(isDeviceRevoked(403, { error: 'forbidden' }), false);
  assert.equal(isDeviceRevoked(403, { status: 'csrf_failed' }), false);
  // session 過期是 401、由 session_guard 處理
  assert.equal(isDeviceRevoked(401, { status: 'session_expired' }), false);
  assert.equal(isDeviceRevoked(200, { status: 'ok' }), false);
  assert.equal(isDeviceRevoked(403, null), false);
  assert.equal(isDeviceRevoked(403, undefined), false);
});

test('reportIfDeviceRevoked：命中時導回 /，且冪等（第二次不重複導）', () => {
  __resetForTests();
  const w = { location: { href: '/devices' } };
  globalThis.window = w;
  reportIfDeviceRevoked(403, { status: 'device_not_approved' });
  assert.equal(w.location.href, '/');
  // 已踢出後，換新的 location 再呼叫也不再導向
  const w2 = { location: { href: '/accounts' } };
  globalThis.window = w2;
  reportIfDeviceRevoked(403, { status: 'device_not_approved' });
  assert.equal(w2.location.href, '/accounts');
  delete globalThis.window;
});

test('reportIfDeviceRevoked：非命中不導向', () => {
  __resetForTests();
  const w = { location: { href: '/audit' } };
  globalThis.window = w;
  reportIfDeviceRevoked(200, { status: 'ok' });
  reportIfDeviceRevoked(403, { error: 'forbidden' });
  assert.equal(w.location.href, '/audit');
  delete globalThis.window;
});
