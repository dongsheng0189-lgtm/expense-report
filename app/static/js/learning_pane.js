// 會計「分類學習」分頁：檢視/釘選/取消/刪列/刪關鍵詞。
import { escapeHtml } from './admin_util.js';

export function badgeFor(group) {
  const chosen = group.chosen_category_id;
  if (chosen == null) return '學習中';
  const row = (group.rows || []).find((r) => r.category_id === chosen);
  if (row && row.pinned) return '釘選';
  return '高信心';
}

export async function renderLearning(container, api) {
  container.innerHTML = '<div class="wk-empty">載入中…</div>';
  const { status, data } = await api.learningList();
  if (status !== 200 || data.status !== 'ok') {
    container.innerHTML = '<div class="wk-empty">載入失敗</div>';
    return;
  }
  const groups = data.groups || [];
  if (!groups.length) {
    container.innerHTML = '<div class="wk-empty">尚無學習資料（會計核銷後累積，或手動新增釘選）</div>';
    return;
  }
  const rowsHtml = groups.map((g) => `
    <tr>
      <td data-label="關鍵詞">${escapeHtml(g.keyword)}</td>
      <td data-label="採用">${escapeHtml((g.rows.find((r) => r.category_id === g.chosen_category_id) || {}).category_name || '—')}
        <span class="wk-badge">${badgeFor(g)}</span></td>
      <td data-label="分佈">${g.rows.map((r) => `${escapeHtml(r.category_name || '?')}×${r.count}${r.pinned ? '📌' : ''}`).join('、')}</td>
      <td class="wk-rowbtns">
        <button class="wk-btn wk-btn-danger-soft" data-act="delkw" data-kw="${escapeHtml(g.keyword)}" type="button">刪除</button>
      </td>
    </tr>`).join('');
  container.innerHTML = `
    <div class="wk-card">
      <div class="wk-card-head"><span class="wk-card-title">分類學習</span></div>
      <div class="table-wrap"><table class="wk-table">
        <thead><tr><th>關鍵詞</th><th>採用分類</th><th>分佈</th><th>操作</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table></div>
    </div>`;
  container.querySelectorAll('[data-act="delkw"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm(`確定刪除關鍵詞「${btn.dataset.kw}」的所有學習？`)) return;
      await api.learningDeleteKeyword({ keyword: btn.dataset.kw });
      renderLearning(container, api);
    });
  });
}
