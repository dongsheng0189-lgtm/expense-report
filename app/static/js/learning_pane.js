// 會計「分類學習」分頁：檢視/釘選/取消/刪列/刪關鍵詞 + 手動新增釘選種子。
import { escapeHtml } from './admin_util.js';
import { categoryOptionsHtml } from './expenses_util.js';
import { wkConfirm } from './wk_modal.js';

export function badgeFor(group) {
  const chosen = group.chosen_category_id;
  if (chosen == null) return '學習中';
  const row = (group.rows || []).find((r) => r.category_id === chosen);
  if (row && row.pinned) return '釘選';
  return '高信心';
}

export function badgeClassFor(group) {
  const label = badgeFor(group);
  if (label === '釘選') return 'wk-badge-scope';
  if (label === '高信心') return 'wk-badge-done';
  return 'wk-badge-neutral';
}

function seedFormHtml(categories) {
  return `
    <div class="wk-toolbar-row wk-learning-seed">
      <input class="wk-input" id="lp-seed-kw" type="text" placeholder="關鍵詞（例：珍奶）">
      <select class="wk-select" id="lp-seed-cat">${categoryOptionsHtml(categories, null)}</select>
      <button class="wk-btn wk-btn-primary" id="lp-seed-add" type="button">新增釘選</button>
      <span class="wk-msg" id="lp-seed-msg"></span>
    </div>`;
}

function rowDistHtml(g) {
  return g.rows.map((r) => `
    <div class="wk-learning-row">
      <span>${escapeHtml(r.category_name || '?')}×${r.count}${r.pinned ? '📌' : ''}</span>
      <span class="wk-rowbtns">
        ${r.pinned
          ? `<button class="wk-btn wk-btn-sm" data-act="unpin" data-kw="${escapeHtml(g.keyword)}" data-cid="${r.category_id}" type="button">取消釘選</button>`
          : `<button class="wk-btn wk-btn-sm wk-btn-ok-soft" data-act="pin" data-kw="${escapeHtml(g.keyword)}" data-cid="${r.category_id}" type="button">釘選</button>`}
        <button class="wk-btn wk-btn-sm wk-btn-danger-soft" data-act="delrow" data-kw="${escapeHtml(g.keyword)}" data-cid="${r.category_id}" type="button">刪這列</button>
      </span>
    </div>`).join('');
}

export async function renderLearning(container, api) {
  container.innerHTML = '<div class="wk-empty">載入中…</div>';
  const [listRes, catRes] = await Promise.all([api.learningList(), api.categories()]);
  const { status, data } = listRes;
  if (status !== 200 || data.status !== 'ok') {
    container.innerHTML = '<div class="wk-empty">載入失敗</div>';
    return;
  }
  const categories = (catRes.status === 200 && catRes.data.status === 'ok') ? catRes.data.categories : [];
  const groups = data.groups || [];
  const rowsHtml = groups.map((g) => `
    <tr>
      <td data-label="關鍵詞">${escapeHtml(g.keyword)}</td>
      <td data-label="AI分類">${escapeHtml((g.rows.find((r) => r.category_id === g.chosen_category_id) || {}).category_name || '—')}
        <span class="wk-badge ${badgeClassFor(g)}">${badgeFor(g)}</span></td>
      <td data-label="會計自定義">${rowDistHtml(g)}</td>
      <td class="wk-rowbtns">
        <button class="wk-btn wk-btn-sm wk-btn-danger-soft" data-act="delkw" data-kw="${escapeHtml(g.keyword)}" type="button">刪除關鍵詞</button>
      </td>
    </tr>`).join('');
  container.innerHTML = `
    <div class="wk-card">
      <div class="wk-card-head"><span class="wk-card-title">分類學習</span></div>
      <div class="wk-card-body">${seedFormHtml(categories)}</div>
      ${groups.length ? `<div class="table-wrap"><table class="wk-table">
        <thead><tr><th>關鍵詞</th><th>AI分類</th><th>會計自定義</th><th>操作</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table></div>` : '<div class="wk-empty">尚無學習資料（會計核銷後累積，或手動新增釘選）</div>'}
    </div>`;

  const seedMsg = container.querySelector('#lp-seed-msg');
  container.querySelector('#lp-seed-add').addEventListener('click', async () => {
    seedMsg.textContent = '';
    const kw = container.querySelector('#lp-seed-kw').value.trim();
    const catSel = container.querySelector('#lp-seed-cat');
    const category_id = catSel.value === '' ? null : Number(catSel.value);
    if (!kw) { seedMsg.textContent = '請輸入關鍵詞'; return; }
    if (category_id == null) { seedMsg.textContent = '請選擇分類'; return; }
    const { status: pinStatus } = await api.learningPin({ keyword: kw, category_id });
    if (pinStatus !== 200) { seedMsg.textContent = '新增失敗，請確認輸入'; return; }
    renderLearning(container, api);
  });

  container.querySelectorAll('[data-act="pin"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await api.learningPin({ keyword: btn.dataset.kw, category_id: Number(btn.dataset.cid) });
      renderLearning(container, api);
    });
  });
  container.querySelectorAll('[data-act="unpin"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await api.learningUnpin({ keyword: btn.dataset.kw, category_id: Number(btn.dataset.cid) });
      renderLearning(container, api);
    });
  });
  container.querySelectorAll('[data-act="delrow"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const ok = await wkConfirm({
        title: '刪除分類列',
        desc: `確定刪除關鍵詞「${btn.dataset.kw}」對此分類的學習列？`,
        danger: true,
      });
      if (!ok) return;
      await api.learningDeleteRow({ keyword: btn.dataset.kw, category_id: Number(btn.dataset.cid) });
      renderLearning(container, api);
    });
  });
  container.querySelectorAll('[data-act="delkw"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const ok = await wkConfirm({
        title: '刪除關鍵詞',
        desc: `確定刪除關鍵詞「${btn.dataset.kw}」的所有學習？`,
        danger: true,
      });
      if (!ok) return;
      await api.learningDeleteKeyword({ keyword: btn.dataset.kw });
      renderLearning(container, api);
    });
  });
}
