import { test } from 'node:test';
import assert from 'node:assert/strict';
import { action_label, status_label, renderTrailRows } from '../../app/static/js/audit_util.js';

test('action_label 對映（五種動作全中文 + 未知回原字串）', () => {
  assert.equal(action_label('edit'), '修改');
  assert.equal(action_label('check'), '簽核');
  assert.equal(action_label('reconcile'), '核銷');
  assert.equal(action_label('reject'), '退回');
  assert.equal(action_label('move_period'), '挪期');
  assert.equal(action_label('weird'), 'weird');
  assert.equal(action_label(''), '');
  assert.equal(action_label(undefined), '');
});

test('status_label 對映（總表查詢新狀態不再全部顯示「待稽核」）', () => {
  assert.equal(status_label('submitted'), '待稽核');
  assert.equal(status_label('audited'), '已稽核');
  assert.equal(status_label('reconciled'), '已核銷');
  assert.equal(status_label('rejected'), '會計退回');
  assert.equal(status_label('weird'), 'weird');
  assert.equal(status_label(''), '');
  assert.equal(status_label(undefined), '');
});

test('renderTrailRows 空陣列', () => {
  assert.match(renderTrailRows([]), /無修改記錄/);
  assert.match(renderTrailRows(null), /無修改記錄/);
});

test('renderTrailRows 多筆保留順序 + 含動作中文', () => {
  const html = renderTrailRows([
    { actor_name: '小明', ts: '2026-07-09T02:00:00+00:00', action: 'edit' },
    { actor_name: '主管', ts: '2026-07-09T03:00:00+00:00', action: 'check' },
  ]);
  assert.ok(html.indexOf('小明') < html.indexOf('主管'));  // 順序保留
  assert.match(html, /修改/);
  assert.match(html, /簽核/);
});

test('renderTrailRows 顯示改動內容 A→B', () => {
  const html = renderTrailRows([
    { actor_name: '小明', ts: '2026-07-09T02:00:00+00:00', action: 'edit',
      changes: [{ field: '金額', from: 100, to: 250 }, { field: '分類', from: '餐飲', to: '交通' }] },
  ]);
  assert.match(html, /金額 10\.0→25\.0/);   // 金額欄遮罩後顯示
  assert.match(html, /分類 餐飲→交通/);
});

test('renderTrailRows 空值顯示（空）', () => {
  const html = renderTrailRows([
    { actor_name: '小明', ts: '2026-07-09T02:00:00+00:00', action: 'edit',
      changes: [{ field: '分類', from: null, to: '交通' }] },
  ]);
  assert.match(html, /分類 （空）→交通/);
});

test('renderTrailRows：金額欄要遮罩，分類/備註原樣不動', () => {
  const html = renderTrailRows([
    { actor_name: '王小明', ts: '2026-08-07T02:00:00Z', action: 'edit',
      changes: [
        { field: '金額', from: 500, to: 600 },
        { field: '分類', from: '文具', to: '餐費' },
        { field: '備註', from: '買原子筆', to: '買便當' },
      ] },
  ]);
  assert.match(html, /金額 50\.0→60\.0/);
  assert.match(html, /分類 文具→餐費/);
  assert.match(html, /備註 買原子筆→買便當/);
  assert.doesNotMatch(html, /500/);
  assert.doesNotMatch(html, /600/);
});

test('renderTrailRows：金額為空仍顯示（空），不會變成 0.0', () => {
  const html = renderTrailRows([
    { actor_name: '王小明', ts: '2026-08-07T02:00:00Z', action: 'edit',
      changes: [{ field: '金額', from: null, to: 600 }] },
  ]);
  assert.match(html, /金額 （空）→60\.0/);
});
