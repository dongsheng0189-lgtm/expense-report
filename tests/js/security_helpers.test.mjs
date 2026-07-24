import test from 'node:test';
import assert from 'node:assert';
import { parseLockKey, remainingMinutes } from '../../app/static/js/security_helpers.mjs';

test('parseLockKey splits uid and ip', () => {
  assert.deepStrictEqual(parseLockKey('devABC12345|203.0.113.7'),
    { uid: 'devABC12345', ip: '203.0.113.7' });
  assert.deepStrictEqual(parseLockKey('-|1.2.3.4'), { uid: '-', ip: '1.2.3.4' });
});

test('remainingMinutes rounds up from now', () => {
  const future = new Date(Date.now() + 20 * 60 * 1000).toISOString();
  const m = remainingMinutes(future, Date.now());
  assert.ok(m >= 19 && m <= 20);
  assert.strictEqual(remainingMinutes(new Date(Date.now() - 1000).toISOString(), Date.now()), 0);
});
