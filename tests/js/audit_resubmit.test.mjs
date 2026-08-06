import test from 'node:test';
import assert from 'node:assert';
import { showResubmitTag } from '../../app/static/js/audit_util.js';

test('被退回後重新確認過的單要顯示標記', () => {
  assert.equal(showResubmitTag({ status: 'audited', resubmitted_at: '2026-08-06T06:30:00Z' }), true);
});

test('核銷後標記仍留著——主管回顧那一班時「這張被退回過」仍是有效事實', () => {
  assert.equal(showResubmitTag({ status: 'reconciled', resubmitted_at: '2026-08-06T06:30:00Z' }), true);
});

test('目前又被退回時不顯示——總表已有退回標示，再說「已重新確認」會誤導', () => {
  assert.equal(showResubmitTag({ status: 'rejected', resubmitted_at: '2026-08-06T06:30:00Z' }), false);
});

test('沒被退回過的單不顯示', () => {
  assert.equal(showResubmitTag({ status: 'audited', resubmitted_at: null }), false);
  assert.equal(showResubmitTag({ status: 'audited' }), false);
});

test('item 缺漏也不能炸', () => {
  assert.equal(showResubmitTag({}), false);
});
