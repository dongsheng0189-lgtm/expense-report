import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  formatAmount, lightLabel, businessDateDisplay, parseAmountInput, categoryOptionsHtml, sumAmounts,
} from '../../app/static/js/expenses_util.js';
import { formatMasked } from '../../app/static/js/amount_mask.js';

test('formatAmount 遮罩後千分位 + 固定一位小數 + null', () => {
  assert.equal(formatAmount(1290), '129.0');
  assert.equal(formatAmount(52300), '5,230.0');
  assert.equal(formatAmount(null), '—');
});

test('sumAmounts 分為單位加總、避免浮點誤差、忽略非數值', () => {
  assert.equal(sumAmounts([{ amount: 1290 }, { amount: 50 }, { amount: 999.5 }]), 2339.5);
  assert.equal(sumAmounts([{ amount: 0.1 }, { amount: 0.2 }]), 0.3);        // 非 0.30000000000000004
  assert.equal(sumAmounts([{ amount: 100 }, { amount: null }, {}]), 100);   // null/缺欄忽略
  assert.equal(sumAmounts([]), 0);
  assert.equal(sumAmounts(null), 0);
});

test('lightLabel maps', () => {
  assert.equal(lightLabel('green'), '🟢');
  assert.equal(lightLabel('yellow'), '🟡');
  assert.equal(lightLabel('red'), '🔴');
});

test('parseAmountInput 去千分位/幣別/空白後還原成真值(×10)', () => {
  assert.deepEqual(parseAmountInput('120'), { value: 1200, valid: true });
  assert.deepEqual(parseAmountInput('1,200'), { value: 12000, valid: true });
  assert.deepEqual(parseAmountInput('NT$ 523.0'), { value: 5230, valid: true });
  assert.deepEqual(parseAmountInput(''), { value: null, valid: false });
  assert.deepEqual(parseAmountInput('abc'), { value: null, valid: false });
});

test('businessDateDisplay taiwan', () => {
  // 台灣 07:59 的 UTC = 2026-07-06T23:59Z → 顯示日期 2026-07-07（此函式只做格式化日期，不做 08:00 分界）
  assert.equal(businessDateDisplay('2026-07-06T23:59:00+00:00'), '2026-07-07');
});

test('categoryOptionsHtml builds optgroups + selected + 未分類', () => {
  const tree = [{ id: 1, name: '廚房支出', items: [{ id: 3, name: '食材' }, { id: 4, name: '中廚物料' }] }];
  const html = categoryOptionsHtml(tree, 4);
  assert.ok(html.includes('<option value="">未分類</option>'));
  assert.ok(html.includes('<optgroup label="廚房支出">'));
  assert.ok(html.includes('<option value="3">食材</option>'));
  assert.ok(html.includes('<option value="4" selected>中廚物料</option>'));
});

test('categoryOptionsHtml empty tree still has 未分類', () => {
  const html = categoryOptionsHtml([], null);
  assert.ok(html.includes('<option value="">未分類</option>'));
  assert.ok(!html.includes('<optgroup'));
});

test('categoryOptionsHtml 無子類的大類→粗體 optgroup + 同名可選 option（如 特支）', () => {
  const tree = [
    { id: 9, name: '特支', items: [] },
    { id: 1, name: '廚房支出', items: [{ id: 3, name: '食材' }] },
  ];
  const html = categoryOptionsHtml(tree, null);
  // 特支 用 optgroup 讓大類名稱與其他大類一樣「原生粗體」，底下同名 option 可選（值＝大類 id）
  // （原生 <select> 無法把單一 <option> 的 font-weight 呈現為粗體，故用 optgroup 標題）
  assert.ok(html.includes('<optgroup label="特支"><option value="9">特支</option></optgroup>'));
  // 有子類的照舊是 optgroup
  assert.ok(html.includes('<optgroup label="廚房支出">'));
});

test('categoryOptionsHtml 無子類大類可被 selected', () => {
  const tree = [{ id: 9, name: '特支', items: [] }];
  const html = categoryOptionsHtml(tree, 9);
  assert.ok(html.includes('<optgroup label="特支"><option value="9" selected>特支</option></optgroup>'));
});

test('往返防迴歸：填值→不修改→存回，金額必須完全不變', () => {
  // 模擬「開啟編輯畫面(填 formatMasked 的文字)→使用者沒改→送出(parseAmountInput)」。
  // 25000 會填成 '2,500.0'，順便驗證千分位逗號能被正確剝掉。
  for (const real of [1, 50, 500, 1290, 25000, 99999, -500, -1250]) {
    const shownInInput = formatMasked(real).text;
    const sentBack = parseAmountInput(shownInInput).value;
    assert.equal(sentBack, real, `真值 ${real} 往返後變成 ${sentBack}`);
  }
});

test('往返防迴歸：所有整數都要能原封不動存回', () => {
  for (let real = 1; real <= 20000; real += 1) {
    const sentBack = parseAmountInput(formatMasked(real).text).value;
    assert.equal(sentBack, real, `真值 ${real} 往返後變成 ${sentBack}`);
  }
});
