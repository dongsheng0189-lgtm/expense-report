import test from 'node:test';
import assert from 'node:assert';
import { auditErrMsg } from '../../app/static/js/audit_util.js';

test('封月擋寫要講真正的原因，不能只說「儲存失敗」', () => {
  assert.equal(
    auditErrMsg(409, { message: 'period_closed' }, '金額/分類/備註儲存失敗'),
    '此單所屬期間已封月，不能修改或打勾',
  );
});

test('狀態不對的兩種 409 各自有訊息', () => {
  assert.equal(auditErrMsg(409, { message: 'not editable' }, 'x'), '此單目前狀態不能修改');
  assert.equal(auditErrMsg(409, { message: 'not checkable' }, 'x'), '此單目前狀態不能打勾');
});

test('其餘狀況回退到呼叫端給的預設訊息', () => {
  assert.equal(auditErrMsg(500, {}, '分類儲存失敗'), '分類儲存失敗');
  assert.equal(auditErrMsg(400, { message: 'note_too_long' }, '備註儲存失敗'), '備註儲存失敗');
  assert.equal(auditErrMsg(409, { message: '未知' }, '打勾失敗'), '打勾失敗');
  // data 缺漏也不能炸
  assert.equal(auditErrMsg(409, undefined, '打勾失敗'), '打勾失敗');
  assert.equal(auditErrMsg(409, null, '打勾失敗'), '打勾失敗');
});
