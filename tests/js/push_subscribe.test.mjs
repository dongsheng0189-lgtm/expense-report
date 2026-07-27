import { test } from 'node:test';
import assert from 'node:assert';
import { urlBase64ToUint8Array, getPushState } from '../../app/static/js/push_subscribe.js';

test('urlBase64ToUint8Array 解 base64url + padding', () => {
  // 'AQID' = bytes [1,2,3]
  const out = urlBase64ToUint8Array('AQID');
  assert.deepStrictEqual(Array.from(out), [1, 2, 3]);
});

test('urlBase64ToUint8Array 處理 base64url 字元 (-_ )', () => {
  // base64url '-_' 對應 base64 '+/'
  const out = urlBase64ToUint8Array('-_8');   // -> bytes [251, 255]
  assert.deepStrictEqual(Array.from(out), [251, 255]);
});

test('getPushState 在無 Notification/serviceWorker 環境回 supported:false', async () => {
  const st = await getPushState();
  assert.strictEqual(st.supported, false);
  assert.strictEqual(st.subscribed, false);
});
